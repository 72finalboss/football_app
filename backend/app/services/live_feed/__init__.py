"""Live feed: provider adapters (ESPN, football-data.org, API-Football) behind one `LiveFeedProvider` interface, and
the `LiveFeed` that syncs and refreshes fixtures through them."""

from app.services.live_feed.feed import LiveFeed
from app.services.live_feed.fixture import ExternalFixtureData, FeedUnavailableError
from app.services.live_feed.provider import LiveFeedProvider, ProviderCapabilities

__all__ = ["ExternalFixtureData", "FeedUnavailableError", "LiveFeed", "LiveFeedProvider", "ProviderCapabilities"]
