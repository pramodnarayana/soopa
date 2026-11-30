"""
Platform Shared Services Layer (Layer 3)
========================================
Provisions core components used by all bounded contexts:
- ECS Fargate Cluster
- Application Load Balancer
- Observability (CloudWatch, OpenObserve)
"""

import json

import pulumi
import pulumi_aws as aws
import pulumi_random as random
from alb import provision_load_balancer
from ecr import provision_ecr
from ecs_cluster import provision_cluster
from infra_seedwork.network import provision_dns_validated_sni_certificate

_env = pulumi.get_stack()
_prefix = f"{_env}-"
_TAGS = {"ManagedBy": "pulumi", "Component": "platform", "Environment": _env}

# ── Stack Reference to Foundation & Data ──────────────────────────────────────
config = pulumi.Config()
foundation_stack_ref = config.get("foundation_stack") or f"organization/foundation/{_env}"
foundation = pulumi.StackReference(foundation_stack_ref)

data_stack_ref = config.get("data_stack") or f"organization/data/{_env}"
data = pulumi.StackReference(data_stack_ref)

global_db_secret_arn = data.require_output("global_db_secret_arn")
edi_shard_db_secret_arn = data.require_output("edi_shard_db_secret_arn")

vpc_id = foundation.require_output("vpc_id")
public_subnets = [
    foundation.require_output("public_subnet_a_id"),
    foundation.require_output("public_subnet_b_id"),
]
private_subnets = [
    foundation.require_output("private_subnet_a_id"),
    foundation.require_output("private_subnet_b_id"),
]
app_sg_id = foundation.require_output("app_sg_id")
main_alb_sg_id = foundation.require_output("main_alb_sg_id")


# ── Dynamic Certificate Lookup & Domain ───────────────────────────────────────
root_domain = config.require("root_domain")
staging_domain = config.require("staging_domain")

# Dynamically find the Issued certificate for our domain (no hardcoded ARNs!)
cert = aws.acm.get_certificate(domain=root_domain, most_recent=True, statuses=["ISSUED"])

# ── Application Load Balancer ─────────────────────────────────────────────────
alb_resources = provision_load_balancer(
    prefix=_prefix,
    subnets=public_subnets,
    sg_id=main_alb_sg_id,
    tags=_TAGS,
    cert_arn=cert.arn,
)
main_alb = alb_resources.load_balancer
main_listener = alb_resources.app_listener
main_http_listener = alb_resources.http_listener
obs_listener = alb_resources.observability_listener

# ── Per-Tenant AS2 Wildcard SNI Certificate (*.as2.<domain>) ──────────────────
# Standard *.staging.flowwolf.io wildcard TLS only matches one DNS label and does
# not cover <tenant-slug>.as2.<domain>. Provision a dedicated DNS-validated ACM
# certificate and attach it to the HTTPS ALB listener via SNI.
hosted_zone = aws.route53.get_zone_output(name=staging_domain)
as2_base_domain = f"as2.{staging_domain}"
as2_wildcard_domain = f"*.{as2_base_domain}"
as2_test_wildcard_domain = f"*.test.{as2_base_domain}"

as2_sni_cert = provision_dns_validated_sni_certificate(
    name=f"{_prefix}as2-wildcard",
    domain_name=as2_wildcard_domain,
    hosted_zone_id=hosted_zone.id,
    listener_arn=main_listener.arn,
    tags=_TAGS,
)

as2_test_sni_cert = provision_dns_validated_sni_certificate(
    name=f"{_prefix}as2-test-wildcard",
    domain_name=as2_test_wildcard_domain,
    hosted_zone_id=hosted_zone.id,
    listener_arn=main_listener.arn,
    tags=_TAGS,
)

# ── ECS Cluster ───────────────────────────────────────────────────────────────
ecs_cluster, cloud_map_namespace = provision_cluster(prefix=_prefix, tags=_TAGS, vpc_id=vpc_id)


# ── Universal Event Bus (PostgreSQL Pub/Sub — Zero AWS SNS) ───────────────────
# Platform topic fan-out is backed by `pubsub.platform_topic_subscriptions` in global_db.
# Removing `provision_event_bus` cleanly retires the legacy AWS SNS topic on rollout.
platform_events_topic_uri = "db://topic/platform-events-topic"

# ── Container Registries ──────────────────────────────────────────────────────
zitadel_ecr_repo, casdoor_ecr_repo, app_ecr_repo, openobserve_ecr_repo = provision_ecr(
    prefix=_prefix, tags=_TAGS
)

# ── App Defaults Secret ───────────────────────────────────────────────────────
# Stores application-level shared credentials that must NOT be injected as
# plaintext ECS environment variables. Compute stacks reference the exported
# ARN and inject via ECS secrets (Secrets Manager at runtime), keeping values
# out of the AWS Console task definition view and Pulumi state files.
#
# The password value is read securely from AWS SSM Parameter Store at deploy time.
# Ops must create this parameter out-of-band once:
#   aws ssm put-parameter --name "/{_env}/platform/identity_default_user_password" \
#     --value "<generated-password>" --type SecureString
identity_pwd_param = aws.ssm.get_parameter_output(
    name=f"/{_env}/platform/identity_default_user_password",
    with_decryption=True,
)
identity_default_user_password = pulumi.Output.secret(identity_pwd_param.value)

secret_recovery_window_days = config.get_int("secret_recovery_window_days") or 0

config_sync_internal_token = random.RandomPassword(
    f"{_prefix}config-sync-internal-token",
    length=48,
    special=False,
)

app_defaults_secret = aws.secretsmanager.Secret(
    f"{_prefix}app-defaults",
    name=f"{_prefix}app-defaults",
    description="Shared application-level credentials for platform services (identity seed password, internal config watch token).",
    recovery_window_in_days=secret_recovery_window_days,
    tags=_TAGS,
)
aws.secretsmanager.SecretVersion(
    f"{_prefix}app-defaults-version",
    secret_id=app_defaults_secret.id,
    secret_string=pulumi.Output.all(
        pwd=identity_default_user_password,
        sync_token=config_sync_internal_token.result,
    ).apply(
        lambda args: json.dumps(
            {
                "identity_default_user_password": args["pwd"],
                "config_sync_internal_token": args["sync_token"],
            }
        )
    ),
)

# ── Dedicated Database Field Encryption Key (Isolated Blast Radius) ──────────
# Cryptographically secure 32-byte (64-char hex) key for SecurityProvider (AES-256-GCM / Fernet).
# Stored in its own dedicated secret with retain_on_delete=True and a minimum 7-day
# recovery window (30 days in production) so accidental stack deletion never renders
# encrypted customer credentials unreadable.
db_encryption_key = random.RandomBytes(
    f"{_prefix}db-encryption-key",
    length=32,
    opts=pulumi.ResourceOptions(
        additional_secret_outputs=["hex", "base64"],
        retain_on_delete=True,
    ),
)
db_encryption_key_recovery_days = 30 if _env == "production" else 7
db_encryption_key_secret = aws.secretsmanager.Secret(
    f"{_prefix}db-encryption-key",
    name=f"platform/{_prefix}db-encryption-key",
    description="Dedicated 32-byte field-level DB encryption key (AES-256-GCM / Fernet).",
    recovery_window_in_days=db_encryption_key_recovery_days,
    tags=_TAGS,
    opts=pulumi.ResourceOptions(retain_on_delete=True),
)
aws.secretsmanager.SecretVersion(
    f"{_prefix}db-encryption-key-version",
    secret_id=db_encryption_key_secret.id,
    secret_string=pulumi.Output.secret(db_encryption_key.hex),
    opts=pulumi.ResourceOptions(retain_on_delete=True),
)

# ── Shared Platform ECS Task Execution Role ──────────────────────────────────
# Used by the Amazon ECS container agent across all compute stacks in the cluster.
# Grants permissions to pull images from ECR, stream logs to CloudWatch, and
# retrieve container secrets from Secrets Manager.
# Provisioned once by the Platform/Infra pipeline to guarantee global propagation
# before any application rollout begins.
_region = aws.get_region()
_identity = aws.get_caller_identity()

ecs_execution_role = aws.iam.Role(
    f"{_prefix}ecs-execution-role",
    assume_role_policy=json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "ecs-tasks.amazonaws.com"},
                    "Action": "sts:AssumeRole",
                }
            ],
        }
    ),
    tags=_TAGS,
)

aws.iam.RolePolicyAttachment(
    f"{_prefix}ecs-execution-role-attach",
    role=ecs_execution_role.name,
    policy_arn="arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy",
)

aws.iam.RolePolicy(
    f"{_prefix}ecs-execution-role-secrets-policy",
    role=ecs_execution_role.id,
    policy=pulumi.Output.all(
        global_db_secret_arn,
        edi_shard_db_secret_arn,
        app_defaults_secret.arn,
    ).apply(
        lambda args: json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": ["secretsmanager:GetSecretValue"],
                        "Resource": [
                            *[arn for arn in args if arn],
                            f"arn:aws:secretsmanager:{_region.name}:{_identity.account_id}:secret:platform/{_prefix}casdoor-admin-oauth-*",
                        ],
                    },
                    {
                        "Effect": "Allow",
                        "Action": ["logs:CreateLogGroup"],
                        "Resource": "*",
                    },
                ],
            }
        )
    ),
)

# ── Exports ───────────────────────────────────────────────────────────────────
pulumi.export("ecs_cluster_arn", ecs_cluster.arn)
pulumi.export("ecs_cluster_name", ecs_cluster.name)
pulumi.export("cloud_map_namespace_id", cloud_map_namespace.id)
pulumi.export("cloud_map_namespace_arn", cloud_map_namespace.arn)
pulumi.export("cloud_map_namespace_name", cloud_map_namespace.name)
pulumi.export("main_alb_listener_arn", main_listener.arn)
pulumi.export("main_alb_http_listener_arn", main_http_listener.arn)
pulumi.export("main_alb_obs_listener_arn", obs_listener.arn)
pulumi.export("main_alb_dns_name", main_alb.dns_name)
pulumi.export("main_alb_zone_id", main_alb.zone_id)
pulumi.export("staging_domain", staging_domain)
pulumi.export("as2_base_domain", as2_base_domain)
pulumi.export("as2_wildcard_domain", as2_wildcard_domain)
pulumi.export("as2_wildcard_cert_arn", as2_sni_cert.certificate_arn)
pulumi.export("as2_test_wildcard_domain", as2_test_wildcard_domain)
pulumi.export("as2_test_wildcard_cert_arn", as2_test_sni_cert.certificate_arn)

pulumi.export("pubsub_platform_events_topic_uri", platform_events_topic_uri)
pulumi.export("sns_platform_events_topic_arn", platform_events_topic_uri)
pulumi.export("zitadel_ecr_repo_url", zitadel_ecr_repo.repository_url)
pulumi.export("casdoor_ecr_repo_url", casdoor_ecr_repo.repository_url)
pulumi.export("ecr_repository_url", app_ecr_repo.repository_url)
pulumi.export("openobserve_ecr_repo_url", openobserve_ecr_repo.repository_url)

pulumi.export("app_defaults_secret_arn", app_defaults_secret.arn)
pulumi.export("db_encryption_key_secret_arn", db_encryption_key_secret.arn)
pulumi.export("ecs_execution_role_arn", ecs_execution_role.arn)
pulumi.export("ecs_execution_role_name", ecs_execution_role.name)
