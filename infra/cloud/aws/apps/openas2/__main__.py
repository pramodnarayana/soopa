"""
Application Layer - Testing: OpenAS2 Partner
=============================================
Provisions a standalone OpenAS2 ECS Fargate service for integration testing.
"""

import json

import pulumi
import pulumi_aws as aws
from config_validation import derive_default_test_as2_id, validate_as2_id
from infra_seedwork import ObservabilityDefaults, StackEnvironment
from infra_seedwork.ecr import attach_ecr_lifecycle_policy
from infra_seedwork.ecs import build_awslogs_log_config, provision_fargate_service
from infra_seedwork.network import provision_target_group_and_rule, validate_dns_label

_env = pulumi.get_stack()
_prefix = f"{_env}-"
_TAGS = {"ManagedBy": "pulumi", "Component": "openas2", "Environment": _env}

config = pulumi.Config()
if _env == StackEnvironment.PRODUCTION:
    raise ValueError("OpenAS2 testing infrastructure cannot be deployed to production.")
foundation_stack_ref = config.get("foundation_stack") or f"organization/foundation/{_env}"
platform_stack_ref = config.get("platform_stack") or f"organization/platform/{_env}"
obs_stack_ref = config.get("openobserve_stack") or f"organization/organization-openobserve/{_env}"
desired_count = config.get_int("desired_count")

if desired_count is None:
    desired_count = 1  # Active during working hours; powered down at night via schedule

foundation = pulumi.StackReference(foundation_stack_ref)
platform = pulumi.StackReference(platform_stack_ref)
obs = pulumi.StackReference(obs_stack_ref)

vpc_id = foundation.require_output("vpc_id")
private_subnets = [
    foundation.require_output("private_subnet_a_id"),
    foundation.require_output("private_subnet_b_id"),
]
app_sg_id = foundation.require_output("app_sg_id")

ecs_cluster_arn = platform.require_output("ecs_cluster_arn")
main_alb_listener_arn = platform.require_output("main_alb_listener_arn")
staging_domain = platform.require_output("staging_domain")
namespace_name = platform.require_output("cloud_map_namespace_name")
obs_endpoint = obs.require_output("openobserve_endpoint")
obs_user_arn = obs.require_output("openobserve_user_secret_arn")
obs_pass_arn = obs.require_output("openobserve_password_secret_arn")

image_tag = config.get("image_tag") or "latest"

_region = aws.get_region()

# ── ECR Repository ────────────────────────────────────────────────────────────
# The OpenAS2 requires a custom image with embedded Java/XML configs.
ecr_repo = aws.ecr.Repository(
    f"{_prefix}openas2",
    name=f"{_prefix}openas2",
    image_tag_mutability="MUTABLE",
    force_delete=True,
    tags=_TAGS,
)
configured_max_images = config.get_int("max_image_count")
max_image_count = (
    configured_max_images
    if configured_max_images is not None
    else ObservabilityDefaults.DEFAULT_ECR_MAX_IMAGE_COUNT
)

attach_ecr_lifecycle_policy(
    f"{_prefix}openas2",
    ecr_repo,
    max_image_count=max_image_count,
    untagged_retention_days=1,
)
ecr_image_uri = pulumi.Output.concat(ecr_repo.repository_url, f":{image_tag}")


# ── Execution Role ────────────────────────────────────────────────────────────
execution_role = aws.iam.Role(
    f"{_prefix}openas2-ecs-execution-role",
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
    f"{_prefix}openas2-ecs-exec-role-attach",
    role=execution_role.name,
    policy_arn="arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy",
)
aws.iam.RolePolicy(
    f"{_prefix}openas2-ecs-exec-secrets-policy",
    role=execution_role.id,
    policy=pulumi.Output.all(obs_user_arn, obs_pass_arn).apply(
        lambda args: json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": "secretsmanager:GetSecretValue",
                        "Resource": [args[0], args[1]],
                    },
                    {
                        "Effect": "Allow",
                        "Action": "logs:CreateLogGroup",
                        "Resource": "*",
                    },
                ],
            }
        )
    ),
)

# ── Target Group & ALB Rule ───────────────────────────────────────────────────
# OpenAS2 returns HTTP 411 (Length Required) on plain GET / — it IS responding,
# and the 200-499 range natively includes 411.
tg_arn = provision_target_group_and_rule(
    name=f"{_prefix}openas2",
    vpc_id=vpc_id,
    port=10080,
    health_check_path="/",
    health_check_matcher="200-499",
    listener_arn=main_alb_listener_arn,
    path_pattern="/*",
    host_header=pulumi.Output.concat("openas2.", staging_domain),
    priority=60,
    tags=_TAGS,
)

# ── S3 Outbox Bucket (Sidecar) ────────────────────────────────────────────────
# Strictly bind the bucket name to the environment to prevent global collisions
target_bucket_name = f"openas2-flowwolf-{_env}-outbox"

outbox_bucket = aws.s3.BucketV2(
    f"{_prefix}openas2-outbox",
    bucket=target_bucket_name,
    force_destroy=True,
    tags=_TAGS,
)

# Cost optimization: Expire test transit objects (>1 byte) after 1 day while keeping
# 0-byte S3 console folder marker keys (`GREATLAKES_AS2/`, etc.) intact permanently.
aws.s3.BucketLifecycleConfigurationV2(
    f"{_prefix}openas2-outbox-lifecycle",
    bucket=outbox_bucket.id,
    rules=[
        aws.s3.BucketLifecycleConfigurationV2RuleArgs(
            id="expire-test-payloads",
            status="Enabled",
            filter=aws.s3.BucketLifecycleConfigurationV2RuleFilterArgs(
                object_size_greater_than=1,
            ),
            expiration=aws.s3.BucketLifecycleConfigurationV2RuleExpirationArgs(
                days=1,
            ),
        )
    ],
)

# ── ECS Service ───────────────────────────────────────────────────────────────
# The OpenAS2 container needs the FLOWWOLF_AS2_URL injected so the entrypoint
# can template the partnerships.xml with the V1 per-tenant AWS inbound URL.
raw_test_tenant_slug = config.get("test_tenant_slug")
test_tenant_slug = validate_dns_label(
    "staging-test" if raw_test_tenant_slug is None else raw_test_tenant_slug,
    field_name="test_tenant_slug",
)
raw_test_as2_id = config.get("test_as2_id")
test_as2_id = (
    derive_default_test_as2_id(test_tenant_slug)
    if raw_test_as2_id is None
    else validate_as2_id(raw_test_as2_id, field_name="test_as2_id")
)
raw_test_as2_test_id = config.get("test_as2_test_id")
test_as2_test_id = (
    validate_as2_id(f"{test_as2_id}_TEST", field_name="test_as2_test_id")
    if raw_test_as2_test_id is None
    else validate_as2_id(raw_test_as2_test_id, field_name="test_as2_test_id")
)

outbox_stations = (test_as2_id, test_as2_test_id)
for station_id in outbox_stations:
    aws.s3.BucketObjectv2(
        f"{_prefix}openas2-outbox-folder-{station_id.lower().replace('_', '-')}",
        bucket=outbox_bucket.id,
        key=f"{station_id}/",
        content="",
        content_type="application/x-directory",
        tags=_TAGS,
    )

outbox_root_path = "/opt/openas2/data/outbox"
stations_arg = " ".join(outbox_stations)

flowwolf_as2_url = pulumi.Output.concat(
    "https://", test_tenant_slug, ".as2.", staging_domain, "/inbox"
)
flowwolf_test_as2_url = pulumi.Output.concat(
    "https://", test_tenant_slug, ".test.as2.", staging_domain, "/inbox"
)

fargate_service = provision_fargate_service(
    name=f"{_prefix}openas2",
    cluster_arn=ecs_cluster_arn,
    ecr_image_uri=ecr_image_uri,
    command=[],
    port=10080,
    target_group_arn=tg_arn,
    subnets=private_subnets,
    security_group_id=app_sg_id,
    execution_role_arn=execution_role.arn,
    desired_count=desired_count,
    cpu="512",
    memory="1024",
    environment_vars=[
        {"name": "FLOWWOLF_AS2_URL", "value": flowwolf_as2_url},
        {"name": "FLOWWOLF_TEST_AS2_URL", "value": flowwolf_test_as2_url},
    ],
    extra_task_policy_statements=[
        {
            "Sid": "OpenAs2OutboxList",
            "Effect": "Allow",
            "Action": ["s3:ListBucket"],
            "Resource": outbox_bucket.arn,
        },
        {
            "Sid": "OpenAs2OutboxObjectMove",
            "Effect": "Allow",
            "Action": ["s3:GetObject", "s3:DeleteObject"],
            "Resource": outbox_bucket.arn.apply(lambda arn: f"{arn}/*"),
        },
    ],
    volumes=[{"name": "outbox-volume"}],
    app_mount_points=[
        {
            "sourceVolume": "outbox-volume",
            "containerPath": outbox_root_path,
            "readOnly": False,
        }
    ],
    sidecar_container={
        "name": "s3-poller",
        "image": "amazon/aws-cli:2.15.11",
        "entryPoint": ["sh", "-c"],
        "command": [
            f'mkdir -p "{outbox_root_path}/.staging" "{outbox_root_path}/error"; '
            f"for station in {stations_arg}; do "
            f'mkdir -p "{outbox_root_path}/$station" "{outbox_root_path}/.staging/$station"; '
            "done; "
            "while true; do "
            f"for station in {stations_arg}; do "
            f'if ! keys=$(aws s3api list-objects-v2 --bucket "{target_bucket_name}" --prefix "$station/" '
            "--query \"Contents[?Size > \\`0\\` && !ends_with(Key, '/')].Key\" --output text); then "
            'echo "s3-poller: list-objects-v2 failed for ${station}/" >&2; continue; '
            "fi; "
            'printf "%s\\n" "$keys" | tr "\\t" "\\n" | while IFS= read -r key; do '
            '[ -z "$key" ] || [ "$key" = "None" ] && continue; '
            'fname=$(basename "$key"); '
            f'if aws s3 mv "s3://{target_bucket_name}/$key" "{outbox_root_path}/.staging/$station/$fname"; then '
            f'mv "{outbox_root_path}/.staging/$station/$fname" "{outbox_root_path}/$station/$fname" || echo "s3-poller: failed to move $fname" >&2; '
            "fi; "
            "done; "
            "done; "
            "sleep 30; done",
        ],
        "essential": False,
        "logConfiguration": build_awslogs_log_config(
            group_name=f"/ecs/{_prefix}openas2",
            region_name=_region.name,
            stream_prefix="s3-poller",
        ),
        "mountPoints": [
            {
                "sourceVolume": "outbox-volume",
                "containerPath": outbox_root_path,
                "readOnly": False,
            }
        ],
    },
    firelens_endpoint=obs_endpoint,
    obs_user_secret_arn=obs_user_arn,
    obs_password_secret_arn=obs_pass_arn,
    enable_execute_command=True,
    use_spot=config.get_bool("use_spot") if config.get_bool("use_spot") is not None else True,
    tags=_TAGS,
)


# ── Exports ───────────────────────────────────────────────────────────────────
pulumi.export("openas2_ecr_repository_url", ecr_repo.repository_url)
pulumi.export("openas2_url", pulumi.Output.concat("https://openas2.", staging_domain, "/as2/inbox"))
