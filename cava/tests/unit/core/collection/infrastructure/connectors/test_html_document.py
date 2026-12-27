import pytest

from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement


def blocks(html: str) -> tuple[str, ...]:
    return HtmlDocument.parse(html).main.text_blocks()


def is_nav(element: HtmlElement) -> bool:
    return element.tag == "nav"


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<p>limite de <b>2</b> por <span>CPF</span></p>", ("limite de 2 por CPF",)),
        ("<p>one</p><p>two</p>", ("one", "two")),
        ("<div>before<p>inside</p>after</div>", ("before", "inside", "after")),
        ("one<br>two", ("one", "two")),
        ("<p>R$&nbsp;1.099,90 &amp; caf&eacute; &#36;</p>", ("R$ 1.099,90 & café $",)),
        ("<p>  many \n\t spaces\u00a0\u00a0here </p>", ("many spaces here",)),
        ("<p> </p><p>&nbsp;</p>", ()),
        ("", ()),
    ],
)
def test_text_blocks(html: str, expected: tuple[str, ...]) -> None:
    assert blocks(html) == expected


@pytest.mark.parametrize("tag", ["script", "style", "noscript", "template", "head"])
def test_what_a_reader_does_not_see_is_not_text(tag: str) -> None:
    assert blocks(f"<{tag}>hidden</{tag}><p>seen</p>") == ("seen",)


def test_unclosed_tags_keep_their_text_apart() -> None:
    assert blocks("<ul><li>one<li>two</ul><p>three<p>four") == ("one", "two", "three", "four")


def test_an_end_tag_without_a_start_is_ignored() -> None:
    assert blocks("</div><p>one</section> two</p>") == ("one two",)


def test_main_leaves_out_the_rest_of_the_page() -> None:
    assert blocks("<body><p>out</p><main><p>in</p></main><p>out</p></body>") == ("in",)


def test_without_main_the_whole_page_counts() -> None:
    assert blocks("<body><p>one</p><p>two</p></body>") == ("one", "two")


def test_excluded_elements_give_neither_text_nor_links() -> None:
    main = HtmlDocument.parse('<nav>menu <a href="/menu">x</a></nav><p>text <a href="/kept">y</a></p>').main

    assert main.text_blocks(excluding=is_nav) == ("text y",)
    assert main.links(excluding=is_nav) == ("/kept",)


def test_links_come_in_order_with_their_repeats() -> None:
    html = '<a href="/b">b</a><div><a href="/a?x=1&amp;y=2">a</a></div><a>no address</a><a href="/b">b</a>'

    assert HtmlDocument.parse(html).main.links() == ("/b", "/a?x=1&y=2", "/b")


def test_links_can_be_chosen_by_the_element() -> None:
    html = (
        '<a class="x" href="/1">1</a><p class="x"><a href="/2">2</a><a class="x" href="/3">3</a></p><a class="x">4</a>'
    )
    main = HtmlDocument.parse(html).main

    assert main.links(only=lambda link: link.attributes.get("class") == "x") == ("/1", "/3")
    assert main.links(only=lambda _: False) == ()


def test_an_excluded_part_wins_over_the_choice_of_links() -> None:
    main = HtmlDocument.parse('<nav><a href="/menu">x</a></nav><a href="/kept">y</a><a href="/other">z</a>').main

    assert main.links(excluding=is_nav, only=lambda link: link.attributes["href"] != "/other") == ("/kept",)


def test_an_unclosed_link_does_not_swallow_the_next_one() -> None:
    main = HtmlDocument.parse('<a href="/1">one<a href="/2">two</a><p>text</p>').main

    assert main.links() == ("/1", "/2")
    assert main.text_blocks(excluding=lambda element: element.attributes.get("href") == "/1") == ("two", "text")


def test_scripts_are_found_by_id_and_type_with_their_raw_text() -> None:
    document = HtmlDocument.parse(
        '<script id="data" type="application/json">{"a": "<b>&amp;</b>"}</script>'
        '<script type="application/ld+json">1</script><script type=" Application/LD+JSON ">2</script>'
    )

    assert document.script_by_id("data") == '{"a": "<b>&amp;</b>"}'
    assert document.script_by_id("other") is None
    assert document.scripts_of_type("application/ld+json") == ("1", "2")


def test_very_deep_nesting_does_not_raise() -> None:
    depth = 5_000

    assert blocks("<div>" * depth + "deep" + "</div>" * depth) == ("deep",)


def test_the_title_and_the_headings_are_found_with_their_text() -> None:
    document = HtmlDocument.parse(
        "<head><title>Fan &amp; more</title></head><h1>One <b>two</b></h1><h3>no</h3><div><h2> three\n</h2></div>"
    )

    assert document.title == "Fan & more"
    assert document.headings() == ("One two", "three")
    assert HtmlDocument.parse("<p>x</p>").title is None


@pytest.mark.parametrize("tag", ["script", "style", "noscript", "template"])
def test_headings_and_ids_that_are_not_shown_are_left_out(tag: str) -> None:
    document = HtmlDocument.parse(f'<{tag} id="a"><h1 id="b">hidden</h1></{tag}><h1 id="c">seen</h1><p id="d">x</p>')

    assert document.headings() == ("seen",)
    assert document.element_ids() == {"c", "d"}


def test_content_misplaced_in_the_head_still_counts() -> None:
    document = HtmlDocument.parse('<head><h1 id="a">seen</h1>')

    assert document.headings() == ("seen",)
    assert document.element_ids() == {"a"}
