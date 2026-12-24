"""check_release.py lets a consistent release through and stops every kind of mismatch."""

import sys

import pytest
from check_release import find_problems, notes

OLD = "\n## 0.1.0 - 2026-01-31\n\n- First.\n"
READY = "# Changelog\n\n## 0.2.0 - 2026-02-28\n\n- New.\n" + OLD
PENDING = "# Changelog\n\n## Unreleased\n\n- New.\n" + OLD


@pytest.mark.parametrize(
    "case",
    [
        ("0.2.0", "0.2.0", READY, "v0.2.0"),
        ("0.2.0", "0.2.0", READY),
        ("0.2.0", "0.2.0", PENDING),  # the version is raised, the release is not made yet
        ("0.1.0", "0.1.0", PENDING),  # work after a release
        ("0.2.0", "0.2.0", READY.replace("## 0.2.0", "## Unreleased\n\n## 0.2.0"), "v0.2.0"),
    ],
)
def test_consistent(case):
    assert find_problems(*case) == []


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        (("0.2.0", "0.1.0", READY, "v0.2.0"), "plugin.json"),
        (("0.2.0", "0.2.0", READY, "v0.2.1"), "the tag is v0.2.1"),
        (("0.2.0", "0.2.0", READY, "0.2.0"), "the tag is 0.2.0"),
        (("0.2.0", "0.2.0", PENDING, "v0.2.0"), "no section"),
        (("0.2.0", "0.2.0", READY.replace("- New.", ""), "v0.2.0"), "no section"),
        (
            ("0.2.0", "0.2.0", READY.replace("## 0.2.0", "## Unreleased\n\n- Forgotten.\n\n## 0.2.0"), "v0.2.0"),
            "move it",
        ),
        (("0.1.0", "0.1.0", READY), "already has 0.2.0"),
        (("0.2.0", "0.2.0", "# Changelog\n" + OLD), "says nothing about 0.2.0"),
        (("0.2.0", "0.2.0", READY.replace("0.2.0 - 2026-02-28", "0.2.0")), "expected"),
        (("0.2.0", "0.2.0", READY + "\n## Unreleased\n\n- Late.\n"), "must be the first"),
        (("0.2.0", "0.2.0", READY + "\n## 0.1.5 - 2026-02-01\n\n- Late.\n"), "newest to the oldest"),
        (("0.2", "0.2", READY), "must look like"),
    ],
)
def test_mismatch(case, expected):
    assert expected in "\n".join(find_problems(*case))


def test_notes():
    assert notes(READY, "0.2.0") == "- New."


if __name__ == "__main__":  # dev/tools/run_tests.py runs every file as a script
    sys.exit(pytest.main(["-q", __file__]))
