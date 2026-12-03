"""Apache Iceberg REST catalog resource backed by Cloudflare Basin Catalog (R2 Data Catalog).

Every Bronze ingest asset writes atomic Iceberg snapshots through this resource
so Bronze carries schema evolution, snapshot history, and time travel while
downstream MotherDuck dbt models remain decoupled from Iceberg DDL limitations.
"""

from typing import Any, Literal

import polars as pl
from dagster import ConfigurableResource
from pydantic import PrivateAttr
from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.exceptions import NamespaceAlreadyExistsError


# ConfigurableResource is generic with no default arg in dagster's stubs.
class IcebergResource(ConfigurableResource):  # pyright: ignore[reportMissingTypeArgument]
    """Read and write Apache Iceberg tables in Cloudflare R2 Data Catalog.

    Produces: authenticated PyIceberg RestCatalog operations over Bronze tables.
    Depends on: Basin Catalog URI, warehouse name, and dual-scope API token.
    Used by: every Bronze ingest asset and Bronze Iceberg snapshot checks.
    """

    catalog_uri: str
    warehouse: str
    token: str
    namespace: str = "bronze"
    catalog_name: str = "r2_bronze"

    _catalog_cache: RestCatalog | None = PrivateAttr(default=None)

    def _catalog(self) -> RestCatalog:
        # 1. Lazily instantiate and cache the PyIceberg RestCatalog client.
        if self._catalog_cache is None:
            self._catalog_cache = RestCatalog(
                name=self.catalog_name,
                warehouse=self.warehouse,
                uri=self.catalog_uri,
                token=self.token,
            )
        return self._catalog_cache

    def ensure_namespace(self, namespace: str | None = None) -> None:
        """Create the target Iceberg namespace if it does not already exist."""
        target_ns = namespace or self.namespace
        catalog = self._catalog()
        # 1. Avoid duplicate-namespace errors by checking existing namespaces first.
        existing = {ns[0] for ns in catalog.list_namespaces() if ns}
        if target_ns in existing:
            return
        try:
            catalog.create_namespace(target_ns)
        except NamespaceAlreadyExistsError:
            return

    def table_exists(self, table_name: str, *, namespace: str | None = None) -> bool:
        """Return True if ``namespace.table_name`` exists in the catalog."""
        target_ns = namespace or self.namespace
        return self._catalog().table_exists((target_ns, table_name))

    def write_table(
        self,
        df: pl.DataFrame,
        table_name: str,
        *,
        release: str,
        namespace: str | None = None,
        mode: Literal["overwrite", "append"] = "overwrite",
    ) -> int:
        """Write ``df`` to an Iceberg table, returning the committed snapshot ID."""
        target_ns = namespace or self.namespace
        catalog = self._catalog()
        # 1. Ensure the target namespace exists before loading or creating the table.
        self.ensure_namespace(target_ns)

        # 2. Convert the Polars DataFrame to PyArrow for PyIceberg table I/O.
        arrow_table = df.to_arrow()
        ident = (target_ns, table_name)

        # 3. Create the table or evolve its schema by field name if it already exists.
        if catalog.table_exists(ident):
            table = catalog.load_table(ident)
            with table.update_schema() as update:  # pyright: ignore[reportUnknownMemberType]
                update.union_by_name(arrow_table.schema)  # pyright: ignore[reportUnknownMemberType]
        else:
            table = catalog.create_table(ident, schema=arrow_table.schema)

        # 4. Commit an atomic snapshot tagged with the upstream release version.
        props = {"source_release": release}
        if mode == "append":
            table.append(arrow_table, snapshot_properties=props)
        else:
            table.overwrite(arrow_table, snapshot_properties=props)

        snapshot = table.current_snapshot()
        if snapshot is None:
            raise RuntimeError(f"Iceberg write to {target_ns}.{table_name} produced no snapshot.")
        return int(snapshot.snapshot_id)

    def read_table(self, table_name: str, *, namespace: str | None = None) -> pl.DataFrame:
        """Scan ``namespace.table_name`` from the catalog into a Polars DataFrame."""
        target_ns = namespace or self.namespace
        table = self._catalog().load_table((target_ns, table_name))
        result = pl.from_arrow(table.scan().to_arrow())
        if isinstance(result, pl.Series):
            return result.to_frame()
        return result

    def current_snapshot(
        self, table_name: str, *, namespace: str | None = None
    ) -> dict[str, Any] | None:
        """Return current snapshot metadata for ``namespace.table_name``, or None."""
        target_ns = namespace or self.namespace
        catalog = self._catalog()
        ident = (target_ns, table_name)
        if not catalog.table_exists(ident):
            return None
        table = catalog.load_table(ident)
        snapshot = table.current_snapshot()
        if snapshot is None:
            return None
        summary = dict(snapshot.summary.additional_properties) if snapshot.summary else {}
        if snapshot.summary is not None:
            summary["operation"] = str(snapshot.summary.operation.value)
        return {
            "snapshot_id": int(snapshot.snapshot_id),
            "timestamp_ms": int(snapshot.timestamp_ms),
            "summary": summary,
        }

    def count_rows(self, table_name: str, *, namespace: str | None = None) -> int:
        """Return the current row count of ``namespace.table_name``."""
        return self.read_table(table_name, namespace=namespace).height
