"""The header of an agent's page shuts every way to send data out (22-12-2026 issue)."""

from deskc.server import PRINTING, SANDBOXED, frame_headers
from deskc.wrapper import ancestors, hub_token, token_ok, wrapper_page


def rules(header: str) -> dict[str, str]:
    """The directives of a policy by name."""
    parts = [part.strip() for part in header.split(";")]
    return dict(part.split(" ", 1) for part in parts if " " in part)


def test_a_page_may_run_scripts_but_has_no_origin() -> None:
    policy = SANDBOXED["Content-Security-Policy"]
    assert policy.startswith("sandbox allow-scripts;")
    assert "allow-same-origin" not in policy
    assert "allow-forms" not in policy
    assert "allow-popups" not in policy


def test_a_page_may_not_connect_submit_frame_or_move_the_base() -> None:
    found = rules(SANDBOXED["Content-Security-Policy"])
    assert found["default-src"] == "'none'"
    for directive in ("connect-src", "form-action", "frame-src", "base-uri"):
        assert found[directive] == "'none'", directive


def test_a_page_loads_only_from_itself_and_inline() -> None:
    found = rules(SANDBOXED["Content-Security-Policy"])
    for directive in ("script-src", "style-src", "img-src", "font-src", "media-src"):
        assert "'self'" in found[directive].split(), directive
        assert "http:" not in found[directive], directive
        assert "https:" not in found[directive], directive
        assert "*" not in found[directive].split(), directive


def test_the_printed_page_may_also_open_the_print_dialog() -> None:
    header = PRINTING["Content-Security-Policy"]
    assert header.startswith("sandbox allow-scripts allow-modals;")
    assert rules(header)["connect-src"] == "'none'"


def test_only_a_document_of_the_pdf_kind_may_read_from_the_hub() -> None:
    plain = rules(frame_headers()["Content-Security-Policy"])
    pdf = rules(frame_headers(pdf=True)["Content-Security-Policy"])
    assert plain["connect-src"] == "'none'"
    assert pdf["connect-src"] == "'self'"


def test_the_wrapper_lets_its_frame_load_only_the_page_it_holds() -> None:
    wrapped = wrapper_page("repo.localhost:8765", "/docs/one.html?style=a")
    assert wrapped is not None
    page, headers = wrapped
    found = rules(headers["Content-Security-Policy"])
    assert found["frame-src"] == "http://repo.localhost:8765/docs/one.html"
    assert headers["Content-Security-Policy"].startswith("sandbox allow-scripts;")
    assert f'src="/docs/one.html?style=a&amp;ht={hub_token("/docs/one.html")}"' in page


def test_the_wrapper_refuses_a_host_that_could_add_a_directive() -> None:
    assert wrapper_page("x; frame-src *", "/docs/one.html") is None
    assert wrapper_page(None, "/docs/one.html") is None


def test_the_path_of_the_wrapper_cannot_add_a_directive() -> None:
    wrapped = wrapper_page("h:1", "/docs/a;frame-src *.html")
    assert wrapped is not None
    assert (
        rules(wrapped[1]["Content-Security-Policy"])["frame-src"]
        == "http://h:1/docs/a%3Bframe-src%20%2A.html"
    )


def test_only_a_request_with_the_hub_token_gets_the_page() -> None:
    path = "/docs/one.html"
    assert token_ok(path, hub_token(path))
    assert not token_ok(path, "")
    assert not token_ok("/docs/two.html", hub_token(path))


def test_the_wrapper_puts_the_token_of_its_page_in_the_address_of_the_frame() -> None:
    wrapped = wrapper_page("h:1", "/docs/one.html?style=a&ht=forged")
    assert wrapped is not None
    assert f'src="/docs/one.html?style=a&amp;ht={hub_token("/docs/one.html")}"' in wrapped[0]
    assert "forged" not in wrapped[0]


def test_the_wrapper_may_be_framed_only_by_the_board_and_the_page_has_no_rule() -> None:
    wrapped = wrapper_page("repo.localhost:8765", "/docs/one.html")
    assert wrapped is not None
    found = rules(wrapped[1]["Content-Security-Policy"])
    assert found["frame-ancestors"] == "http://repo.localhost:8765"
    assert "frame-ancestors" not in frame_headers()["Content-Security-Policy"]
    assert ancestors("x; frame-src *") == "frame-ancestors 'none'"
    assert ancestors(None) == "frame-ancestors 'none'"
