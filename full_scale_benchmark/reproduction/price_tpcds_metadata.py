"""Declare PRICE metadata for the canonical TPC-DS SF1 schema, without query labels.

PRICE permits overlapping ctn/dsct lists (e.g. its TPC-H nation keys).
All canonical columns are numeric and receive histograms; semantic categories
also receive original discrete summaries, allowing original range handling.
"""
import json
import pickle
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = {
    'store_sales': 'ss_item_sk ss_customer_sk ss_sold_date_sk ss_store_sk ss_quantity ss_sales_price ss_net_profit ss_ext_discount_amt',
    'catalog_sales': 'cs_item_sk cs_bill_customer_sk cs_sold_date_sk cs_quantity cs_sales_price cs_net_profit cs_ext_discount_amt',
    'web_sales': 'ws_item_sk ws_bill_customer_sk ws_sold_date_sk ws_quantity ws_sales_price ws_net_profit ws_ext_discount_amt',
    'store_returns': 'sr_item_sk sr_customer_sk sr_returned_date_sk sr_store_sk sr_return_quantity sr_return_amt sr_net_loss',
    'item': 'i_item_sk i_category i_class i_brand i_current_price i_wholesale_cost i_manufact_id',
    'customer': 'c_customer_sk c_birth_year c_birth_month c_birth_day c_birth_country c_preferred_cust_flag',
    'date_dim': 'd_date_sk d_year d_moy d_dom d_dow d_qoy d_holiday',
    'store': 's_store_sk s_number_employees s_floor_space s_market_id s_state s_tax_percentage',
}
CATEGORIES = {
    'item': 'i_category i_class i_brand i_manufact_id',
    'customer': 'c_birth_country c_preferred_cust_flag',
    'date_dim': 'd_holiday',
    'store': 's_market_id s_state',
}
PRIMARY_KEYS = {'item': 'i_item_sk', 'customer': 'c_customer_sk', 'date_dim': 'd_date_sk', 'store': 's_store_sk'}

def main():
    output = ROOT / 'full_scale_benchmark/reproduction/metadata/price_tpcds'
    output.mkdir(parents=True, exist_ok=True)
    aliases = {t: 'td_' + str(i) for i, t in enumerate(SCHEMA)}
    metadata = dict(abbrev=aliases, col_type={aliases[t]: dict(ctn=cols.split(), dsct=CATEGORIES.get(t, '').split(), PK=PRIMARY_KEYS.get(t, '').split()) for t, cols in SCHEMA.items()})
    (output / 'abbrev_col_type.pkl').write_bytes(pickle.dumps(metadata, protocol=4))
    (output / 'metadata.json').write_text(json.dumps(dict(metadata=metadata, policy=__doc__), indent=2)+'\n')

if __name__ == '__main__':
    main()
