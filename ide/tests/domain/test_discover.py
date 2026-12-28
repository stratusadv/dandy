from dandy_ide.domain.discover import (
    AUTO_ARCHIVE_CHAT_LIMIT,
    DiscoverLibrary,
    IdeLink,
    parse_ide_link,
    parse_ide_links,
    strip_ide_link_urls,
)


def test_discover_library_orders_by_recent_update_and_auto_archives_beyond_twenty():
    library = DiscoverLibrary()
    created_ids: list[str] = []
    for index in range(23):
        chat = library.create_chat(f"Chat {index}", now=float(index + 1))
        created_ids.append(chat.id)

    assert len(library.active_chats) == AUTO_ARCHIVE_CHAT_LIMIT
    assert library.archived_chat_count == 3
    assert library.active_chats[0].title == "Chat 22"
    assert library.active_chats[-1].title == "Chat 3"
    assert {chat.title for chat in library.archived_chats} == {
        "Chat 0",
        "Chat 1",
        "Chat 2",
    }

    round_trip = DiscoverLibrary.from_dict(library.to_dict())
    assert len(round_trip.active_chats) == AUTO_ARCHIVE_CHAT_LIMIT
    assert round_trip.archived_chat_count == 3


def test_parse_and_strip_ide_links():
    raw = (
        "Check [sound.py](ide://file/dandy_ide/infrastructure/sound.py) "
        "and [Git Changes](ide://changes) or [Theme](ide://setting/appearance.theme)."
    )
    links = parse_ide_links(raw)
    assert links == (
        IdeLink(
            label="sound.py",
            kind="file",
            target="dandy_ide/infrastructure/sound.py",
        ),
        IdeLink(label="Git Changes", kind="changes", target=""),
        IdeLink(label="Theme", kind="setting", target="appearance.theme"),
    )
    assert (
        strip_ide_link_urls(raw)
        == "Check sound.py and Git Changes or Theme."
    )
    assert parse_ide_link("`code_view.py`", "ide://file/app/code_view.py#L9") == IdeLink(
        label="code_view.py",
        kind="file",
        target="app/code_view.py",
        line=9,
    )
    assert parse_ide_link("Docs", "https://example.com") is None


def test_parse_file_line_references_and_markdown_file_links():
    from dandy_ide.domain.discover import parse_file_line_reference
    from dandy_ide.domain.markdown import parse_inline

    assert parse_file_line_reference("dandy_ide/infrastructure/sound.py:27") == IdeLink(
        label="sound.py:27",
        kind="file",
        target="dandy_ide/infrastructure/sound.py",
        line=27,
    )
    assert parse_file_line_reference("explore.py:140-155") == IdeLink(
        label="explore.py:140-155",
        kind="file",
        target="explore.py",
        line=140,
        end_line=155,
    )
    assert parse_file_line_reference("links.py#L23-L35") == IdeLink(
        label="links.py:23-35",
        kind="file",
        target="links.py",
        line=23,
        end_line=35,
    )
    assert parse_file_line_reference("justfile:12") == IdeLink(
        label="justfile:12",
        kind="file",
        target="justfile",
        line=12,
    )
    assert parse_file_line_reference("127.0.0.1:8000") is None
    assert parse_file_line_reference("12:30") is None
    assert parse_file_line_reference("https://example.com/app.py:10") is None

    assert parse_ide_link(
        "explore.py:140", "dandy_ide/infrastructure/workspace_renderer/explore.py#L140-L155"
    ) == IdeLink(
        label="explore.py:140",
        kind="file",
        target="dandy_ide/infrastructure/workspace_renderer/explore.py",
        line=140,
        end_line=155,
    )

    spans = parse_inline("Check `sound.py:27-32` and dandy_ide/file_tree.py:19 (not 127.0.0.1:8000).")
    code_span = next(s for s in spans if s.code)
    assert code_span.ide_link == IdeLink(
        label="sound.py:27-32", kind="file", target="sound.py", line=27, end_line=32
    )
    plain_ref = next(s for s in spans if not s.code and s.ide_link is not None)
    assert plain_ref.text == "dandy_ide/file_tree.py:19"
    assert plain_ref.ide_link == IdeLink(
        label="file_tree.py:19", kind="file", target="dandy_ide/file_tree.py", line=19
    )
    assert all("127.0.0.1:8000" not in s.text or s.ide_link is None for s in spans)


def test_discover_chat_set_title_normalizes_and_bounds_words():
    library = DiscoverLibrary()
    chat = library.create_chat()

    assert chat.set_title("   ") is False
    assert chat.title == "New Chat"

    assert (
        chat.set_title('  "Investigate GPU texture upload bottleneck during panel slides."  ')
        is True
    )
    assert chat.title == "Investigate GPU texture upload bottleneck during panel slides"
    assert chat.set_title("Investigate GPU texture upload bottleneck during panel slides") is False

    assert (
        chat.set_title(
            "One two three four five six seven eight nine ten eleven twelve thirteen fourteen"
        )
        is True
    )
    assert len(chat.title.split()) == 10


def test_discover_three_frame_breathing_cycle_and_next_step_delay():
    from dandy_ide.domain.animation import (
        DISCOVER_BREATH_STEP_SECONDS,
        discover_breath_frame,
        seconds_until_next_discover_breath,
    )

    step = DISCOVER_BREATH_STEP_SECONDS
    frames = [discover_breath_frame(index * step + 0.01) for index in range(8)]
    assert frames == [0, 1, 2, 1, 0, 1, 2, 1]
    assert 0.0 < seconds_until_next_discover_breath(0.1) <= step


def test_discover_reconcile_selection_keeps_preferred_index_slot():
    library = DiscoverLibrary()
    chats = []
    for idx in range(4):
        chat = library.create_chat(f"Chat {idx}")
        chat.updated_at = 100.0 + idx
        chats.append(chat)
    ordered = library.visible_chats(include_archived=False)
    assert [c.title for c in ordered] == ["Chat 3", "Chat 2", "Chat 1", "Chat 0"]

    library.select_chat(ordered[1].id)
    library.set_chat_archived(ordered[1].id, True)
    library.reconcile_selection(include_archived=False, preferred_index=1)
    assert library.selected_chat is not None
    assert library.selected_chat.title == "Chat 1"

    ordered = library.visible_chats(include_archived=False)
    library.select_chat(ordered[-1].id)
    library.set_chat_archived(ordered[-1].id, True)
    library.reconcile_selection(include_archived=False, preferred_index=len(ordered) - 1)
    assert library.selected_chat is not None
    assert library.selected_chat.title == "Chat 1"


def test_parse_ide_links_deduplicates_variants_and_skips_hostnames():
    from dandy_ide.domain.discover import deduplicate_ide_links

    raw = (
        "Check [auth.py](ide://file/./app/auth.py#L12), "
        "also [auth.py](ide://file/app/auth.py#L12) and auth.py:12 and [auth.py](ide://file/app/auth.py), "
        "plus [auth.py](ide://file/app/auth.py#L48), "
        "and skip api.openai.com:443 or self.workspace:10."
    )
    links = parse_ide_links(raw)
    assert links == (
        IdeLink(label="auth.py:12", kind="file", target="app/auth.py", line=12),
        IdeLink(label="auth.py:48", kind="file", target="app/auth.py", line=48),
    )

    assert parse_ide_link("Specs", "IDE://specs/abc123/") == IdeLink(
        label="Specs", kind="spec", target="abc123"
    )
    assert parse_ide_link("Diff", "ide://git") == IdeLink(label="Diff", kind="changes", target="")
    assert parse_ide_link("Spaces", "ide://file/docs/my%20note.md?line=7") == IdeLink(
        label="Spaces", kind="file", target="docs/my note.md", line=7
    )

    deduped = deduplicate_ide_links(
        [
            IdeLink(label="sound.py", kind="file", target="sound.py"),
            IdeLink(label="sound.py", kind="file", target="ide/sound.py", line=27),
        ]
    )
    assert deduped == (IdeLink(label="sound.py", kind="file", target="ide/sound.py", line=27),)


def test_discover_message_image_paths_and_pending_images_roundtrip():
    library = DiscoverLibrary()
    assert library.add_pending_image(".dandy/attachments/a.png") is True
    assert library.add_pending_image(".dandy/attachments/a.png") is False
    assert library.add_pending_image(".dandy/attachments/b.png") is True
    assert library.remove_pending_image(0) == ".dandy/attachments/a.png"
    assert library.clear_pending_images() == (".dandy/attachments/b.png",)
    assert library.pending_images == []

    chat = library.create_chat()
    msg = chat.add_user_message("", image_paths=(".dandy/attachments/mockup.png",), now=10.0)
    assert msg.image_paths == (".dandy/attachments/mockup.png",)
    assert chat.title == "Image attachment"

    reloaded = DiscoverLibrary.from_dict(library.to_dict())
    assert reloaded.chats[0].messages[0].image_paths == (".dandy/attachments/mockup.png",)
