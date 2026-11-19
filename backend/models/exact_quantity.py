"""NUMERIC on PostgreSQL; exact scaled integers for the RAM SQLite dialect."""
from decimal import Decimal, InvalidOperation
from sqlalchemy import BigInteger, Numeric
from sqlalchemy.types import TypeDecorator


class ExactQuantity(TypeDecorator):
    impl = Numeric(18,3)
    cache_ok = True

    def load_dialect_impl(self,dialect):
        return dialect.type_descriptor(BigInteger() if dialect.name=='sqlite' else Numeric(18,3))

    def process_bind_param(self,value,dialect):
        if value is None: return None
        if isinstance(value,(float,bool)): raise ValueError('exact_quantity_required')
        try:
            number=Decimal(value)
            if not number.is_finite() or not 0<=number<=Decimal('999999999999999.999') or number!=number.quantize(Decimal('.001')):
                raise ValueError('invalid_exact_quantity')
        except InvalidOperation: raise ValueError('invalid_exact_quantity') from None
        return int(number*1000) if dialect.name=='sqlite' else number

    def process_result_value(self,value,dialect):
        if value is None: return None
        return Decimal(value)/1000 if dialect.name=='sqlite' else value
