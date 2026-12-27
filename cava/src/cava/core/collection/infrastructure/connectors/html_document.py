from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser

_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
)
_INLINE_TAGS = frozenset(
    {"a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "del", "em", "font", "i", "ins", "kbd", "mark", "q", "s"}
    | {"small", "span", "strike", "strong", "sub", "sup", "time", "u", "var", "wbr"}
)
_NOT_CONTENT_TAGS = frozenset({"head", "noscript", "script", "style", "template"})
_NOT_RENDERED_TAGS = _NOT_CONTENT_TAGS - {"head"}  # a damaged page can have its content inside `<head>`


@dataclass(slots=True, eq=False)
class HtmlElement:
    tag: str
    attributes: Mapping[str, str] = field(default_factory=dict)
    children: list[HtmlElement | str] = field(default_factory=list)

    def descendants(self, excluding: Callable[[HtmlElement], bool] = lambda _: False) -> Iterator[HtmlElement]:
        """This element and every one below it, in document order; `excluding` leaves out whole branches."""
        return self._elements(excluding)

    def links(
        self,
        excluding: Callable[[HtmlElement], bool] = lambda _: False,
        only: Callable[[HtmlElement], bool] = lambda _: True,
    ) -> tuple[str, ...]:
        """The `href` of every link in the content that passes `only`, in document order.

        `excluding` also leaves out everything below the element; `only` looks at the link alone.
        """
        return tuple(
            element.attributes["href"]
            for element in self._elements(lambda element: element.tag in _NOT_CONTENT_TAGS or excluding(element))
            if element.tag == "a" and "href" in element.attributes and only(element)
        )

    def text_blocks(self, excluding: Callable[[HtmlElement], bool] = lambda _: False) -> tuple[str, ...]:
        """The text a reader sees as separate pieces, with single spaces; inline tags do not split a piece."""
        blocks: list[str] = []
        fragments: list[str] = []

        def end_block() -> None:
            text = " ".join("".join(fragments).split())
            fragments.clear()
            if text:
                blocks.append(text)

        pending: list[HtmlElement | str | None] = [self]  # None: a block ends here
        while pending:
            node = pending.pop()
            if node is None:
                end_block()
            elif isinstance(node, str):
                fragments.append(node)
            elif node.tag in _NOT_CONTENT_TAGS or excluding(node):
                end_block()
            else:
                if node.tag not in _INLINE_TAGS:
                    end_block()
                    pending.append(None)
                pending.extend(reversed(node.children))
        end_block()
        return tuple(blocks)

    def _elements(self, excluding: Callable[[HtmlElement], bool]) -> Iterator[HtmlElement]:
        # A loop and not recursion, here and in `text_blocks`: a damaged page can be nested thousands of levels deep.
        pending = [self]
        while pending:
            element = pending.pop()
            if excluding(element):
                continue
            yield element
            pending.extend(child for child in reversed(element.children) if isinstance(child, HtmlElement))


class HtmlDocument:
    """What is read from a page: script contents, links, texts and element ids. It accepts any text, however damaged."""

    def __init__(self, root: HtmlElement) -> None:
        self._root = root

    @classmethod
    def parse(cls, html: str) -> HtmlDocument:
        builder = _TreeBuilder()
        builder.feed(html)
        builder.close()
        return cls(builder.root)

    @property
    def main(self) -> HtmlElement:
        """`<main>`, or everything when the page has none."""
        return next((element for element in self._root.descendants() if element.tag == "main"), self._root)

    @property
    def title(self) -> str | None:
        return next((_raw_text(element) for element in self._root.descendants() if element.tag == "title"), None)

    def headings(self) -> tuple[str, ...]:
        """The text of each `<h1>` and `<h2>`, in document order."""
        return tuple(" ".join(element.text_blocks()) for element in self._rendered() if element.tag in ("h1", "h2"))

    def element_ids(self) -> frozenset[str]:
        return frozenset(element.attributes["id"] for element in self._rendered() if "id" in element.attributes)

    def script_by_id(self, script_id: str) -> str | None:
        return next(
            (_raw_text(script) for script in self._scripts() if script.attributes.get("id") == script_id),
            None,
        )

    def scripts_of_type(self, script_type: str) -> tuple[str, ...]:
        return tuple(
            _raw_text(script)
            for script in self._scripts()
            if script.attributes.get("type", "").strip().lower() == script_type
        )

    def _rendered(self) -> Iterator[HtmlElement]:
        return self._root.descendants(excluding=lambda element: element.tag in _NOT_RENDERED_TAGS)

    def _scripts(self) -> Iterator[HtmlElement]:
        return (element for element in self._root.descendants() if element.tag == "script")


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = HtmlElement("#document")
        self._open_elements = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":  # links do not nest: a new one ends an unclosed one
            self.handle_endtag(tag)
        element = HtmlElement(tag, {name: value or "" for name, value in reversed(attrs)})  # the first repeat wins
        self._open_elements[-1].children.append(element)
        if tag not in _VOID_TAGS:
            self._open_elements.append(element)

    def handle_endtag(self, tag: str) -> None:
        """Also closes what was left open inside; an end without a start is ignored."""
        for depth in range(len(self._open_elements) - 1, 0, -1):
            if self._open_elements[depth].tag == tag:
                del self._open_elements[depth:]
                return

    def handle_data(self, data: str) -> None:
        self._open_elements[-1].children.append(data)


def _raw_text(element: HtmlElement) -> str:
    return "".join(child for child in element.children if isinstance(child, str))
