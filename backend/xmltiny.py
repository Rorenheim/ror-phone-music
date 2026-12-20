"""A small XML tree on top of expat: Decky's bundled Python has no xml.etree."""

from xml.parsers import expat


class Node:
    __slots__ = ("tag", "attrib", "text", "children")

    def __init__(self, tag: str, attrib: dict):
        self.tag = tag.rsplit(" ", 1)[-1].rsplit(":", 1)[-1]  # local name only
        self.attrib = {k.rsplit(" ", 1)[-1]: v for k, v in attrib.items()}
        self.text = ""
        self.children: list["Node"] = []

    def __iter__(self):
        return iter(self.children)

    def get(self, key, default=None):
        return self.attrib.get(key, default)

    def iter(self):
        yield self
        for child in self.children:
            yield from child.iter()


class ParseError(ValueError):
    pass


def fromstring(data) -> Node:
    if isinstance(data, str):
        data = data.encode("utf-8")
    parser = expat.ParserCreate(namespace_separator=" ")
    stack: list[Node] = []
    root: list[Node] = []

    def start(tag, attrs):
        node = Node(tag, attrs)
        if stack:
            stack[-1].children.append(node)
        else:
            root.append(node)
        stack.append(node)

    def end(tag):
        stack.pop()

    def chars(text):
        if stack:
            stack[-1].text += text

    def refuse(*args):
        raise ParseError("entities are not allowed")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = chars
    parser.EntityDeclHandler = refuse
    try:
        parser.Parse(data, True)
    except expat.ExpatError as exc:
        raise ParseError(str(exc)) from exc
    if not root:
        raise ParseError("empty document")
    return root[0]
