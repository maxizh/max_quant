"""
测试增量更新流程：模拟 fetch_daily_kline() 的增量更新逻辑
"""
import sys, os, pandas as pd
sys.path.insert(0, '.')
from data_fetcher import DataFetcher
from datetime import timedelta

fetcher = DataFetcher(cache_dir='../data')
code = '002182'
cache_file = f'../data/daily_{code}_qfq.csv'

# 1. 读取缓存
df_cached = pd.read_csv(cache_file, parse_dates=["date"])
print(f"1. 缓存数据: {len(df_cached)} 行")
print(f"   最新日期: {df_cached['date'].max()}")
print("   最后3行:")
print(df_cached.tail(3)[['date','close']])

# 2. 调用 _fetch_from_tencent() 获取最新数据
print(f"\n2. 调用 _fetch_from_tencent()...")
df_inc = fetcher._fetch_from_tencent(code, adjust='qfq')
print(f"   拉取成功: {len(df_inc)} 行")
print(f"   最新日期: {df_inc['date'].max()}")
print("   最后5行:")
print(df_inc.tail(5)[['date','close']])

# 3. 检查是否有 06-29 的数据（周日，不应该有）
sunday = pd.Timestamp('2026-06-29')
sunday_rows = df_inc[df_inc['date'] == sunday]
if len(sunday_rows) > 0:
    print(f"\n⚠️ 警告：数据中包含 06-29（周日）的数据！")
    print(sunday_rows[['date','close']])
else:
    print(f"\n✅ 数据中没有 06-29（周日）的数据")

# 4. 模拟增量合并
print(f"\n3. 合并缓存 + 增量数据...")
df_merged = pd.concat([df_cached, df_inc], ignore_index=True)
print(f"   合并后: {len(df_merged)} 行")
df_merged = df_merged.drop_duplicates(subset=["date"], keep="last")
print(f"   去重后: {len(df_merged)} 行")
df_merged = df_merged.sort_values("date").reset_index(drop=True)
print(f"   最新日期: {df_merged['date'].max()}")
print("   最后3行:")
print(df_merged.tail(3)[['date','close']])

# 5. 保存
print(f"\n4. 保存到 {cache_file}...")
df_merged.to_csv(cache_file, index=False)
print(f"   ✅ 保存成功")

# 6. 验证
df_verify = pd.read_csv(cache_file, parse_dates=["date"])
print(f"\n5. 验证保存结果:")
print(f"   行数: {len(df_verify)}")
print(f"   最新日期: {df_verify['date'].max()}")
print("   最后3行:")
print(df_verify.tail(3)[['date','close']])
