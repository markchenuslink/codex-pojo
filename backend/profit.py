"""Net profit per order. Every parameter is editable; defaults are estimates until confirmed."""
import re
from pydantic import BaseModel, Field
from backend import agent_store as store


class Costs(BaseModel):
    confirmed: bool = False
    commission: float = Field(15,ge=0,le=60)      # 平台扣点 %
    returns: float = Field(5,ge=0,le=60)          # 退货破损 %，按售价计
    discount: float = Field(0,ge=0,le=60)         # 比竞品低卖 %
    other: float = Field(0,ge=0,le=10000)         # 每单其他费用
    freight: float = Field(60,ge=0,le=10000)      # 未命中宽度档时的大件运费
    freight_tiers: list[tuple[float,float]] = Field(default=[(24,90),(36,130),(48,180),(60,230),(120,290)],max_length=20)
    freight_sku: dict[str,float] = Field(default_factory=dict)
    min_profit: float = Field(20,ge=0,le=10000)
    min_margin: float = Field(10,ge=0,le=90)


VANITY = 'Bathroom Vanities'


# 未确认前的运费估算，按类目体积粗分。真实费用以「费用参数」里确认的为准。
FREIGHT = [(20,r'^Accessories|Bathroom Accessories|Rugs|Lighting|Lamps|Sinks|Garden Pots'),(30,r'Fans|Mirror|Christmas|Jacks|Ladders|Outdoor Tables|Tool Boxes|Garden Arch|Garden Carts'),
           (110,r'Shower Doors|Beds|TV &|Patio Furniture|Outdoor Heating|Trampolines|Dressers|Bathroom Sets'),(180,r'Sheds|Gazebos|Bathtubs|Carports|Saunas|Bedroom Sets|Greenhouses')]


def estimate(category): return next((fee for fee,pattern in FREIGHT if re.search(pattern,category)),60)


def costs(category):
    saved = store.load('costs',{})
    if category in saved: return Costs(**saved[category])
    return Costs() if category==VANITY else Costs(freight=estimate(category),freight_tiers=[])


def save(category,value):
    saved = store.load('costs',{})
    saved[category] = value.model_dump()
    store.store('costs',saved)


def freight(c,sku,width):
    if sku in c.freight_sku: return c.freight_sku[sku]
    if width:
        for top,fee in sorted(c.freight_tiers):
            if width<=top: return fee
    return c.freight


def margin(price,offer,c,width=None):
    """售价 − 货价 − 大件运费 − 平台扣点 − 退货破损 − 其他"""
    cost = offer.get('cost')
    if not price or price<=0 or not cost or cost<=0: return None
    sale = price*(1-c.discount/100)
    ship = freight(c,offer.get('sku'),width or offer.get('width'))
    fee,loss = sale*c.commission/100,sale*c.returns/100
    net = sale-cost-ship-fee-loss-c.other
    return dict(sale=round(sale,2),cost=cost,freight=ship,commission=round(fee,2),returns=round(loss,2),other=c.other,
                profit=round(net,2),margin=round(100*net/sale,1),estimated=not c.confirmed,
                viable=net>=c.min_profit and 100*net/sale>=c.min_margin,
                break_even=round((cost+ship+c.other)/max(.01,1-(c.commission+c.returns)/100),2))
