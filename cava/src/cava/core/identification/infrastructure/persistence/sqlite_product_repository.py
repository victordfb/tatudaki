from collections import defaultdict
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Connection, Engine, Row, insert, select

from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import (
    BrandedMpn,
    BrandModel,
    CodeText,
    Gtin,
    ProductIdentifiers,
)
from cava.core.identification.infrastructure.persistence.tables import product_gtins, products
from cava.core.shared_kernel.result import Err, Ok, Result


class SqliteProductRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, product: Product) -> Result[None, CodeAlreadyTaken]:
        with self._engine.begin() as connection:
            return insert_product(connection, product)

    def get(self, product_id: ProductId) -> Product | None:
        return self._find(products.c.id == str(product_id.value))

    def all(self) -> tuple[Product, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(select(products).order_by(products.c.id)).all()
            gtins: defaultdict[str, set[Gtin]] = defaultdict(set)
            for gtin_row in connection.execute(select(product_gtins)):
                gtins[gtin_row.product_id].add(Gtin(gtin_row.gtin))
            return tuple(_product_from(row, frozenset(gtins[row.id])) for row in rows)

    def find_by_gtin(self, gtin: Gtin) -> Product | None:
        return self._find(
            products.c.id.in_(select(product_gtins.c.product_id).where(product_gtins.c.gtin == gtin.value))
        )

    def find_by_mpn(self, mpn: BrandedMpn) -> Product | None:
        return self._find(*_same_mpn(mpn))

    def _find(self, *criteria: ColumnElement[bool]) -> Product | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(products).where(*criteria)).one_or_none()
            return None if row is None else _load_product(connection, row)


def insert_product(connection: Connection, product: Product) -> Result[None, CodeAlreadyTaken]:
    """In the caller's transaction; writes nothing when one of the codes has an owner."""
    taken = _taken_code_of(connection, product.identifiers)
    if taken is not None:
        return Err(taken)
    connection.execute(insert(products).values(_product_row_of(product)))
    gtin_rows = [
        {"gtin": gtin.value, "product_id": str(product.product_id.value)} for gtin in sorted(product.identifiers.gtins)
    ]
    if gtin_rows:  # SQLAlchemy rejects an executemany without parameters
        connection.execute(insert(product_gtins), gtin_rows)
    return Ok(None)


def _taken_code_of(connection: Connection, identifiers: ProductIdentifiers) -> CodeAlreadyTaken | None:
    for gtin in sorted(identifiers.gtins):
        owner = connection.execute(
            select(product_gtins.c.product_id).where(product_gtins.c.gtin == gtin.value)
        ).scalar_one_or_none()
        if owner is not None:
            return CodeAlreadyTaken(gtin, ProductId(UUID(owner)))
    if identifiers.mpn is not None:
        owner = connection.execute(select(products.c.id).where(*_same_mpn(identifiers.mpn))).scalar_one_or_none()
        if owner is not None:
            return CodeAlreadyTaken(identifiers.mpn, ProductId(UUID(owner)))
    return None


def _same_mpn(mpn: BrandedMpn) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    return products.c.brand_key == mpn.brand.key, products.c.mpn_key == mpn.mpn.key


def _product_row_of(product: Product) -> dict[str, Any]:
    mpn, model = product.identifiers.mpn, product.identifiers.model
    branded = mpn or model  # they share one brand
    return {
        "id": str(product.product_id.value),
        "name": product.name,
        "brand": None if branded is None else branded.brand.text,
        "model": None if model is None else model.model.text,
        "mpn": None if mpn is None else mpn.mpn.text,
        "brand_key": None if mpn is None else mpn.brand.key,
        "mpn_key": None if mpn is None else mpn.mpn.key,
    }


def _load_product(connection: Connection, row: Row[Any]) -> Product:
    gtins = connection.scalars(select(product_gtins.c.gtin).where(product_gtins.c.product_id == row.id))
    return _product_from(row, frozenset(Gtin(gtin) for gtin in gtins))


def _model_of(row: Row[Any]) -> BrandModel | None:
    return None if row.model is None else BrandModel(CodeText(row.brand), CodeText(row.model))


def _product_from(row: Row[Any], gtins: frozenset[Gtin]) -> Product:
    return Product(
        product_id=ProductId(UUID(row.id)),
        name=row.name,
        identifiers=ProductIdentifiers(
            gtins=gtins,
            mpn=None if row.mpn is None else BrandedMpn(CodeText(row.brand), CodeText(row.mpn)),
            model=_model_of(row),
        ),
    )
