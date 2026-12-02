from seedwork.domain.types import JsonValue


class ASTUtils:
    """
    Utility class for interacting with the JSON AST format used by the translation engine.
    """

    @staticmethod
    def _is_segment_key(k: str) -> bool:
        return k.isupper() and 2 <= len(k) <= 3 and k.isalnum()

    @staticmethod
    def _is_loop_list(v: list[JsonValue]) -> bool:
        if not v:
            return False
        first_item = v[0]
        if isinstance(first_item, dict):
            for sub_k in first_item:
                if ASTUtils._is_segment_key(sub_k):
                    return True
        return False

    @staticmethod
    def _count_segment_node(k: str, v: JsonValue) -> int:
        if ASTUtils._is_segment_key(k):
            if isinstance(v, list) and len(v) > 0:
                if ASTUtils._is_loop_list(v):
                    return ASTUtils.count_segments(v)
                return len(v)
            if isinstance(v, dict):
                return 1
            return 0
        if isinstance(v, (dict, list)):
            return ASTUtils.count_segments(v)
        return 0

    @staticmethod
    def count_segments(txn: JsonValue) -> int:
        """
        Recursively counts the number of valid EDI segments in a transaction AST dictionary.
        """
        if isinstance(txn, dict):
            return sum(ASTUtils._count_segment_node(k, v) for k, v in txn.items())
        if isinstance(txn, list):
            return sum(ASTUtils.count_segments(item) for item in txn)
        return 0
