from cava.app.mediation import MediatrMediator
from cava.core.shared_kernel.messaging import Mediator


def build_mediator() -> Mediator:
    mediator = MediatrMediator()
    # Each bounded context registers its handlers here as it arrives.
    return mediator
