"""TPC-DS SF1 custom conjunctive workload using the existing matched-row harness."""
import os
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[key]='1'
import sys,json,hashlib,select
from pathlib import Path
import numpy as np
import pandas as pd
import duckdb
import importlib.util

ROOT=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('financial_harness',ROOT.parent/'financial_study/run.py')
harness=importlib.util.module_from_spec(spec);spec.loader.exec_module(harness)

# Projection fixed before workload evaluation, identical for every partitioner.
COLUMNS={
 'store_sales':['ss_item_sk','ss_customer_sk','ss_sold_date_sk','ss_store_sk','ss_quantity','ss_sales_price','ss_net_profit','ss_ext_discount_amt'],
 'catalog_sales':['cs_item_sk','cs_bill_customer_sk','cs_sold_date_sk','cs_quantity','cs_sales_price','cs_net_profit','cs_ext_discount_amt'],
 'web_sales':['ws_item_sk','ws_bill_customer_sk','ws_sold_date_sk','ws_quantity','ws_sales_price','ws_net_profit','ws_ext_discount_amt'],
 'store_returns':['sr_item_sk','sr_customer_sk','sr_returned_date_sk','sr_store_sk','sr_return_quantity','sr_return_amt','sr_net_loss'],
 'item':['i_item_sk','i_category','i_class','i_brand','i_current_price','i_wholesale_cost','i_manufact_id'],
 'customer':['c_customer_sk','c_birth_year','c_birth_month','c_birth_day','c_birth_country','c_preferred_cust_flag'],
 'date_dim':['d_date_sk','d_year','d_moy','d_dom','d_dow','d_qoy','d_holiday'],
 'store':['s_store_sk','s_number_employees','s_floor_space','s_market_id','s_state','s_tax_percentage'],
}
DOMAINS={
 'item':[('item','i_item_sk')]+[(t,p+'_item_sk') for t,p in [('store_sales','ss'),('catalog_sales','cs'),('web_sales','ws'),('store_returns','sr')]],
 'customer':[('customer','c_customer_sk'),('store_sales','ss_customer_sk'),('catalog_sales','cs_bill_customer_sk'),('web_sales','ws_bill_customer_sk'),('store_returns','sr_customer_sk')],
 'date':[('date_dim','d_date_sk'),('store_sales','ss_sold_date_sk'),('catalog_sales','cs_sold_date_sk'),('web_sales','ws_sold_date_sk'),('store_returns','sr_returned_date_sk')],
 'store':[('store','s_store_sk'),('store_sales','ss_store_sk'),('store_returns','sr_store_sk')],
}


def workload():
    queries=[]
    for i in range(8):
        category=('Books','Electronics','Home','Sports')[i%4]
        year=1998+i%5; quantity=10+10*i; birth=1930+5*i
        templates=[]
        for table,prefix,customer in [('store_sales','ss','ss_customer_sk'),('catalog_sales','cs','cs_bill_customer_sk'),('web_sales','ws','ws_bill_customer_sk')]:
            templates.extend([
              (table+'_item',f"FROM {table} f, item i WHERE f.{prefix}_item_sk=i.i_item_sk AND i.i_category='{category}' AND f.{prefix}_quantity<={quantity}"),
              (table+'_date',f"FROM {table} f, date_dim d WHERE f.{prefix}_sold_date_sk=d.d_date_sk AND d.d_year={year} AND f.{prefix}_sales_price>={5+5*i}"),
              (table+'_customer',f"FROM {table} f, customer c WHERE f.{customer}=c.c_customer_sk AND c.c_birth_year>={birth} AND f.{prefix}_net_profit>{i}"),
            ])
        templates.extend([
          ('store_sales_store',f"FROM store_sales f, store s WHERE f.ss_store_sk=s.s_store_sk AND s.s_number_employees>={100+20*i} AND f.ss_quantity<={quantity}"),
          ('store_sales_item_date',f"FROM store_sales f, item i, date_dim d WHERE f.ss_item_sk=i.i_item_sk AND f.ss_sold_date_sk=d.d_date_sk AND i.i_category='{category}' AND d.d_year={year} AND f.ss_quantity<={quantity}"),
          ('catalog_sales_item_date',f"FROM catalog_sales f, item i, date_dim d WHERE f.cs_item_sk=i.i_item_sk AND f.cs_sold_date_sk=d.d_date_sk AND i.i_current_price>={10+10*i} AND d.d_year={year} AND f.cs_quantity<={quantity}"),
          ('web_sales_customer_date',f"FROM web_sales f, customer c, date_dim d WHERE f.ws_bill_customer_sk=c.c_customer_sk AND f.ws_sold_date_sk=d.d_date_sk AND c.c_birth_year>={birth} AND d.d_year={year} AND f.ws_quantity<={quantity}"),
          ('store_returns_item_date',f"FROM store_returns f, item i, date_dim d WHERE f.sr_item_sk=i.i_item_sk AND f.sr_returned_date_sk=d.d_date_sk AND i.i_category='{category}' AND d.d_year={year} AND f.sr_return_quantity<={quantity}"),
          ('store_sales_customer_store',f"FROM store_sales f, customer c, store s WHERE f.ss_customer_sk=c.c_customer_sk AND f.ss_store_sk=s.s_store_sk AND c.c_birth_year>={birth} AND s.s_number_employees>={100+20*i} AND f.ss_quantity<={quantity}"),
        ])
        queries.extend(dict(template=t,parameter=i,sql='SELECT COUNT(*) '+body) for t,body in templates)
    return list({q['sql']:q for q in queries}.values())


def load():
    db=duckdb.connect(str(ROOT/'data/tpcds_sf1.duckdb'),read_only=True)
    db.execute('SET threads=1');db.execute("SET memory_limit='6GB'")
    all_counts={t:int(db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0]) for t, in db.execute('SHOW TABLES').fetchall()}
    raw={};tables={};encodings={}
    for t,cols in COLUMNS.items():
        df=db.execute('SELECT '+','.join(cols)+' FROM '+t).df();raw[t]=df;encoded=df.copy()
        for col in cols:
            if pd.api.types.is_numeric_dtype(df[col]):encoded[col]=df[col].to_numpy(dtype=float,na_value=np.nan)
            else:
                categories=sorted(df[col].dropna().unique().tolist());mapping={v:i for i,v in enumerate(categories)}
                encodings[t+'.'+col]=mapping;encoded[col]=df[col].map(mapping).astype(float)
        tables[t]=encoded
    db.close()
    (ROOT/'data_manifest.json').write_text(json.dumps(dict(scale_factor=1,duckdb_version=duckdb.__version__,
       generator='CALL dsdgen(sf=1)',all_table_counts=all_counts,estimator_columns=COLUMNS,
       extension_source='https://extensions.duckdb.org/v1.4.5/osx_arm64/tpcds.duckdb_extension.gz',
       extension_sha256=hashlib.sha256((ROOT/'data/tpcds.duckdb_extension.gz').read_bytes()).hexdigest(),encodings=encodings),indent=2))
    return raw,tables,encodings


if __name__=='__main__':
    harness.ROOT=ROOT;harness.DOMAINS=DOMAINS;harness.load=load;harness.workload=workload
    harness.main('TPC-DS SF 1; projected eight-table custom CQ workload')
