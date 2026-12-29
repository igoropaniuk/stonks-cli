"""The portfolios a dashboard session edits and the files they are saved to.

Nothing here knows about Textual: the dashboard shows the messages these
methods return.
"""

import logging

from stonks_cli.models import Portfolio
from stonks_cli.storage import PortfolioConflictError, PortfolioStore

logger = logging.getLogger(__name__)

READ_ONLY_MSG = "Read-only mode: changes are not saved."


class Workspace:
    """Open portfolios, the stores that save them, and whether edits are allowed.

    ``stores[i]`` saves ``portfolios[i]``; a portfolio without a store (as in
    tests) is kept in memory only.
    """

    def __init__(
        self,
        portfolios: list[Portfolio],
        stores: list[PortfolioStore] | None = None,
        read_only: bool = False,
    ) -> None:
        self.portfolios = portfolios
        self.stores = stores or []
        self.read_only = read_only

    def label(self, idx: int) -> str:
        """Return the display name of portfolio *idx*."""
        return self.portfolios[idx].label(idx)

    def save(self, idx: int) -> str | None:
        """Persist portfolio *idx*; return the message to show if it was not saved.

        When the file was modified elsewhere (for example by the CLI) since
        it was loaded, saving would overwrite that change.  Instead the
        portfolio is reloaded from disk, the in-memory edit is discarded,
        and the message asks the user to repeat it.
        """
        if idx >= len(self.stores):
            return None
        if self.read_only:
            # The edit actions are disabled, so this is a missed path: keep
            # the file as it is and say so rather than write it.
            logger.error("Refusing to save portfolio %d in read-only mode", idx)
            return READ_ONLY_MSG
        store = self.stores[idx]
        try:
            store.save(self.portfolios[idx])
        except PortfolioConflictError:
            logger.warning("Portfolio %s changed on disk; reloading", store.path)
            self.portfolios[idx] = store.load()
            return (
                f"{store.path.name} was changed outside the app and has been "
                "reloaded. Please repeat your edit."
            )
        return None
