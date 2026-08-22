from dataclasses import dataclass
from typing import Iterable, Protocol
from app.services.coverage_service import compress_serial_ranges


class VoterLike(Protocol):
    house_number_normalized: str | None
    serial_number: str | None
    name: str | None


@dataclass
class Household:
    section_type: str
    house_number: str
    total_voters: int
    primary_voter: str | None
    primary_voter_serial: str | None
    primary_voter_age: int | None
    serials_covered: str
    raw_variants: tuple[str, ...]
    members: list[VoterLike]


def _serial_key(value: str | None) -> tuple[int, int | str]:
    if value and value.isdigit(): return (0, int(value))
    return (1, value or "")


def _active(voter: VoterLike) -> bool:
    marker = str(getattr(voter, "status_marker", "") or "").upper()
    return bool(getattr(voter, "is_active", True)) and "DELETED" not in marker and getattr(voter, "section_type", "base") != "deletion"


def group_households(voters: Iterable[VoterLike]) -> list[Household]:
    grouped: dict[tuple[str, str], list[VoterLike]] = {}
    unresolved = 0
    for voter in voters:
        if not _active(voter): continue
        section = str(getattr(voter, "section_type", "base") or "base")
        house = voter.house_number_normalized
        if not house:
            unresolved += 1; house = f"Unresolved House Number #{unresolved}"
        grouped.setdefault((section, house), []).append(voter)
    households: list[Household] = []
    for (section, house), members in grouped.items():
        primary = min(members, key=lambda voter: _serial_key(voter.serial_number))
        ordered = sorted(members, key=lambda voter: _serial_key(voter.serial_number))
        serials_covered = compress_serial_ranges(voter.serial_number for voter in ordered if voter.serial_number)
        raw_variants = tuple(sorted({str(getattr(voter, "house_number_raw", "") or "") for voter in members if getattr(voter, "house_number_raw", None)}))
        households.append(Household(section, house, len(members), primary.name, primary.serial_number, getattr(primary, "age", None), serials_covered, raw_variants, ordered))
    return sorted(households, key=lambda item: (item.section_type, item.house_number.startswith("Unresolved"), _serial_key(item.house_number)))
