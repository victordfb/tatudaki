from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.planning.infrastructure.source_names import RegisteredSourceNames


def test_the_names_are_the_display_names_of_the_sources_not_their_ids() -> None:
    connectors = InMemorySourceConnectors({})

    assert RegisteredSourceNames(connectors).names() == ()


def test_names_follow_the_registration_order() -> None:
    class Registered:
        def sources(self) -> tuple[Source, ...]:
            return (Source(SourceId("mercado-livre"), "Mercado Livre"), Source(SourceId("kabum"), "Kabum"))

    assert RegisteredSourceNames(Registered()).names() == ("Mercado Livre", "Kabum")  # type: ignore[arg-type]
