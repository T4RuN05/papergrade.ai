"""Navigation links must always be clickable markdown, even if the model writes a path.

Live bug: "where do I report a technical glitch" answered with a bare
`/analytics?exam=exam_a95858a5af10` that the manager could not click.
"""

import pytest

from backend.app.chat.orchestrator import (
    _StreamLinkGuard,
    _linkify_portal_paths,
    _path_label,
)


def test_bare_staff_path_becomes_a_clickable_link():
    text = "Aap /branch/batches par jaakar roster dekh sakte hain."
    assert _linkify_portal_paths(text) == (
        "Aap [Batches & Roster](/branch/batches) par jaakar roster dekh sakte hain."
    )


@pytest.mark.parametrize(
    "path,label",
    [
        ("/marks", "Marks & Inspection"),
        ("/revaluation", "Revaluation"),
        ("/academic-analytics", "Academic Analytics"),
        ("/help", "Help"),
        ("/student/portal?tab=exams", "Past Exams"),
        ("/student/analytics", "Analytics"),
        ("/parent/portal?tab=exams", "Past Exams"),
    ],
)
def test_known_routes_get_a_readable_label(path, label):
    assert _path_label(path) == label
    assert f"[{label}]({path})" in _linkify_portal_paths(f"Yahan jayein: {path}")


def test_query_string_and_trailing_marks_stay_intact():
    text = "Open /student/portal?tab=exams, then pick a paper."
    linked = _linkify_portal_paths(text)
    assert "[Past Exams](/student/portal?tab=exams)," in linked


def test_backticked_path_is_converted_to_a_link():
    assert _linkify_portal_paths("See `/revaluation` today.") == (
        "See [Revaluation](/revaluation) today."
    )


def test_existing_markdown_link_is_not_double_wrapped():
    text = "Open [Revaluation](/revaluation) now."
    assert _linkify_portal_paths(text) == text


def test_a_split_path_is_never_emitted_half_linked():
    guard = _StreamLinkGuard({}, "BRANCH_MANAGER")
    out = guard.feed("Yahan jayein: /branch/bat")
    out += guard.feed("ches par roster dekhein.")
    out += guard.flush()
    assert "[Batches & Roster](/branch/batches)" in out
    assert "/branch/bat" not in out.replace("/branch/batches", "")
    assert out.endswith("roster dekhein.")


@pytest.mark.parametrize("step", [1, 2, 3, 4, 5, 7, 11])
def test_stream_split_nested_link_still_emits_one_link(step):
    """Every chunk size, including single characters (the failing case)."""
    guard = _StreamLinkGuard({}, "BRANCH_MANAGER")
    text = (
        "Priya Deshmukh ke exams (Physics):\n\n"
        "details [Marks & Inspection]([Marks & Inspection](/marks)) par jaayein."
    )
    out = "".join(guard.feed(text[i:i + step]) for i in range(0, len(text), step))
    out += guard.flush()
    assert "]([" not in out
    assert out.count("(/marks)") == 1
    assert out.endswith("par jaayein.")
    assert "[Marks & Inspection](/marks)" in out


@pytest.mark.parametrize("step", [1, 3, 7])
def test_bare_path_split_across_chunks_still_links(step):
    guard = _StreamLinkGuard({}, "BRANCH_MANAGER")
    text = "Bare link: /branch/batches par jaayein."
    out = "".join(guard.feed(text[i:i + step]) for i in range(0, len(text), step))
    out += guard.flush()
    assert "[Batches & Roster](/branch/batches)" in out


def test_stream_split_label_is_not_emitted_half_linked():
    guard = _StreamLinkGuard({}, "BRANCH_MANAGER")
    text = "Dekhein [Academic Analytics](/academic-analytics) par."
    out = "".join(guard.feed(text[i:i + 3]) for i in range(0, len(text), 3))
    out += guard.flush()
    assert "[Academic Analytics](/academic-analytics)" in out


def test_link_whose_target_is_a_sentence_loses_the_href():
    text = "Aap [Report Technical Issue](the 'Report Technical Issue' button in the sidebar) use karein."
    cleaned = _linkify_portal_paths(text)
    assert "](the" not in cleaned
    assert "Report Technical Issue" in cleaned


def test_real_http_link_is_preserved():
    text = "See [docs](https://example.com/help page) for more."
    assert "(https://example.com/help page)" in _linkify_portal_paths(text)


def test_nested_link_is_collapsed_to_one_clickable_link():
    text = "Dekhein: [Marks & Inspection]([Marks & Inspection](/marks)) par."
    assert _linkify_portal_paths(text) == "Dekhein: [Marks & Inspection](/marks) par."


def test_unrelated_slashes_are_left_alone():
    text = "Attendance 12/08 aur and/or marks dono theek hain."
    assert _linkify_portal_paths(text) == text


def test_submission_link_still_validated_after_linkifying():
    guard = _StreamLinkGuard({"recent_published_submissions": []}, "STUDENT")
    out = guard.feed("Open [paper](/student/submissions/sub_missing1234) here.")
    out += guard.flush()
    assert "sub_missing1234" not in out
    assert "[paper](/student/portal?tab=exams)" in out
