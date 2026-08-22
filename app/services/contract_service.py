from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class ContractCheck:
    metric: str
    published: int | None
    extracted: int
    difference: int | None
    status: str


def validate_contract_values(values: dict[str, int | None]) -> list[str]:
    errors: list[str] = []
    for prefix in ("base", "add", "del", "net"):
        parts = [values.get(f"{prefix}_{gender}") for gender in ("m", "f", "t")]
        total = values.get(f"{prefix}_total")
        if total is not None and all(part is not None for part in parts) and sum(parts) != total:
            errors.append(f"{prefix} gender sum {sum(parts)} does not equal total {total}")
    for gender in ("m", "f", "t", "total"):
        base, additions, deletions, net = (values.get(f"{prefix}_{gender}") for prefix in ("base", "add", "del", "net"))
        if all(value is not None for value in (base, additions, deletions, net)) and base + additions - deletions != net:
            errors.append(f"net {gender} must equal base + additions - deletions")
    return errors


def extracted_counts(voters: Iterable[Any]) -> dict[str, int]:
    rows = list(voters); result: dict[str, int] = {}
    sections = {"base": "base", "addition": "add", "deletion": "del"}
    for section, prefix in sections.items():
        selected = [row for row in rows if getattr(row, "section_type", "base") == section]
        for gender, suffix in (("M", "m"), ("F", "f"), ("O", "t")):
            result[f"{prefix}_{suffix}"] = sum(getattr(row, "gender", None) == gender for row in selected)
        result[f"{prefix}_total"] = len(selected)
    for suffix in ("m", "f", "t", "total"):
        result[f"net_{suffix}"] = result[f"base_{suffix}"] + result[f"add_{suffix}"] - result[f"del_{suffix}"]
    return result


def compare_contract(contract: Any | None, voters: Iterable[Any]) -> list[ContractCheck]:
    extracted = extracted_counts(voters); checks: list[ContractCheck] = []
    for metric, value in extracted.items():
        published = getattr(contract, metric, None) if contract else None
        difference = value - published if published is not None else None
        checks.append(ContractCheck(metric, published, value, difference, "NOT AVAILABLE" if published is None else "PASS" if difference == 0 else "VARIANCE"))
    return checks
