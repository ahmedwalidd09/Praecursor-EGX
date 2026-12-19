from dataclasses import replace
from datetime import date, datetime, timezone
from praecursor.core.sessions import completed_session, CAIRO

from praecursor.collectors.collection_result import CollectionResult
from praecursor.collectors.market_data_source import MarketDataSource
from praecursor.data.validation import PriceBarValidator
from praecursor.storage.price_cache import PriceCache


class DataManager:
    """
    Coordinates market data sources, validation, and optional caching.

    For now, it fetches data from one selected source and validates the
    returned price bars. Later, this class will compare multiple sources,
    cache results more intelligently, and assign confidence.
    """

    def __init__(
        self,
        sources: list[MarketDataSource],
        validator: PriceBarValidator | None = None,
        minimum_bars: int = 1,
        price_cache: PriceCache | None = None,
    ):
        if not sources:
            raise ValueError("DataManager requires at least one market data source.")

        self.sources = {source.name: source for source in sources}
        self.validator = validator or PriceBarValidator()
        self.minimum_bars = minimum_bars
        self.price_cache = price_cache

    def _latest_egx_trading_day(self, dt) -> date:
        return completed_session(dt)

    def fetch_history(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        source_name: str | None = None,
    ) -> CollectionResult:
        source = self._select_source(source_name)
        end_date = min(end_date, completed_session())
        
        # Check cache if available
        if self.price_cache is not None:
            last_collected = self.price_cache.get_last_collection_time(symbol, source.name)
            if last_collected is not None:
                bars = self.price_cache.load(symbol, source.name, start_date, end_date)
                if len(bars) >= self.minimum_bars:
                    most_recent = max(b.date.date() for b in bars)
                    collected_local = last_collected.astimezone(CAIRO)
                    finalized = collected_local.date() > most_recent or (
                        collected_local.date() == most_recent and collected_local.hour >= 16)
                    if most_recent == end_date and finalized and self.validator.validate(bars, symbol, self.minimum_bars).is_valid:
                        return CollectionResult(
                            symbol=symbol, source_name=source.name, price_bars=bars,
                            collected_at=last_collected,
                            quote_currency=self.price_cache.get_source_quote_currency(
                                symbol, source.name, as_of=datetime.now(timezone.utc)
                            ),
                            warnings=["Loaded finalized prices for the requested completed session from cache"],
                        )

        collection_result = source.fetch_history(symbol, start_date, end_date)

        collection_result.price_bars = [b for b in collection_result.price_bars if start_date <= b.date.date() <= end_date]
        validation_result = self.validator.validate(
            collection_result.price_bars,
            symbol=symbol,
            minimum_bars=self.minimum_bars,
        )

        collection_result.warnings.extend(validation_result.warnings)

        if not validation_result.is_valid:
            if self.price_cache is not None and collection_result.quote_currency and collection_result.reference_url:
                self.price_cache.save(replace(collection_result, price_bars=[]))
            error_text = "; ".join(validation_result.errors)
            raise ValueError(
                f"Invalid price data from {collection_result.source_name} "
                f"for {symbol}: {error_text}"
            )

        if self.price_cache is not None:
            saved_rows = self.price_cache.save(collection_result)
            collection_result.warnings.append(
                f"Saved {saved_rows} rows to SQLite cache."
            )

        return collection_result

    def fetch_intraday_history(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        source_name: str | None = None,
    ) -> CollectionResult:
        source = self._select_source(source_name)
        
        # Check cache if available (not doing 12h check for simplicity, just fetching or using load_intraday)
        from praecursor.collectors._tvdatafeed import Interval
        # Try fetching with 15 minute interval
        # This will fail if source doesn't support interval, but for now we expect TradingViewSource
        if hasattr(source, 'fetch_history') and source.name == "tradingview":
            collection_result = source.fetch_history(symbol, start_date, end_date, interval=Interval.in_15_minute)
        else:
            collection_result = source.fetch_history(symbol, start_date, end_date) # Fallback

        if self.price_cache is not None:
            saved_rows = self.price_cache.save_intraday(collection_result)
            collection_result.warnings.append(
                f"Saved {saved_rows} intraday rows to SQLite cache."
            )

        return collection_result

    def _select_source(self, source_name: str | None) -> MarketDataSource:
        if source_name is None:
            return next(iter(self.sources.values()))

        if source_name not in self.sources:
            available_sources = ", ".join(sorted(self.sources))
            raise ValueError(
                f"Unknown market data source '{source_name}'. "
                f"Available sources: {available_sources}"
            )

        return self.sources[source_name]
