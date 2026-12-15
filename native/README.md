# Solua Rust 扩展

从 native 目录运行 `maturin build --release --locked`，将 wheel 安装在对应的 Bench 环境中。也可以用目标机器的 Python 设置 `PYO3_PYTHON` 并执行 `cargo build --release --locked`。在 Linux 上将生成的 `target/release/libsolua_rust.so` 以 `solua_rust.abi3.so` 为名原子安装在 solua_home 包根目录。不要原地覆盖正在加载的共享库。两种安装方式选其一，包内扩展优先。首次验证环境为 Linux x86_64、Rust 1.90、CPython 3.14。Windows 只运行了 Python 离线测试。

## 运行与回退

- Python 层保留查询、权限和业务单据处理。Rust 接收内存中的数据，不连接数据库。
- 缺少扩展或 API_VERSION 不匹配时使用 Python。设置进程环境变量 SOLUA_DISABLE_RUST=all 可禁用全部计算，也可用逗号分隔 ledger,xlsx,replenish,ageing 选择禁用项。更改部署或环境变量后重启相关 Web 和 worker。
- 工作簿中的 HTML、链接、特殊字符及不支持的值类型交给 Frappe 处理。普通字符串按文本写入，避免执行公式。
- 库存账龄通过 Report 扩展接入标准报表，少于 16 个库存层的队列沿用原生处理。solua_home.api.stock_ageing.execute(filters) 不提供单独的公开 API。普通 FIFO 前缀消耗、加权平均与分桶由 Rust 实现，批次、序列号、LIFO、调拨规则及逐笔舍入仍由 ERPNext 负责。升级 ERPNext 时重新对比 core.execute 与独立入口。
- 第一至四阶段整体回退还需恢复发布前五个 Python 源文件，移除新增的两个 Python 模块及包内扩展，然后重启相关进程。仅禁用 Rust 时仍保留毛利与退货索引优化。

## 验证

从仓库根目录运行 python tests/indexed_reports_check.py、python tests/template_stock_tree_check.py、python tests/gross_profit_export_check.py 和 python tests/document_export_check.py。在初始化过站点的 Bench console 内运行 `import runpy; runpy.run_path("/absolute/path/to/tests/native_compute_check.py")["check"]()`，需要 openpyxl 和已加载的扩展。用实际报表做对照时保持相同的用户、公司、仓库、截止日期和数据快照。

## 第五阶段 5.1 至 5.5

override/report.py 通过 extend_doctype_class 扩展标准 Report 的 execute_module。仅在上游对应模块的 SHA256 与已验证版本相同时启用。升级 ERPNext 后先在隔离环境验证，逐项更新摘要。所有其他报表、非标准报表和快照继续使用 Frappe 原有路径。此版本在 ERPNext 16.36.0、Frappe 16.35.0 验证，库存余额按 4096 条分块处理，使用 Python 3.12 起提供的 itertools.batched。

- profit 在一个请求内按站点、用户和公司复用交货成本、流水和位置索引。按单号每批最多 500 个订单。保留原始 AVG、发票视图及分组视图各自的退货处理。
- analytics 批量计算分仓结转。期间标签由 Frappe 翻译，跨仓加总沿用当前 Python 的 sum。
- balance 在盘点前先刷入已累计的差额。盘点、库存维度、同时显示库龄等场景保留原生规则。
- ageing 只加速较长的普通 FIFO 队列和分桶。转移、批次及序列号的业务规则仍由 ERPNext 负责。

设置 SOLUA_DISABLE_REPORTS=all 可停用四个标准报表的扩展分派，也可用逗号分隔 profit,analytics,balance,ageing。SOLUA_DISABLE_RUST 对 analytics,balance,ageing 同样生效。环境变量变更后重启 Web 和 worker。彻底回滚本轮需使用本轮快照恢复 hooks.py、api/gross_profit.py、api/stock_ageing.py 和 solua_rust.abi3.so，移除新增的 override/report.py、api/profit_compute.py、api/stock_compute.py，清缓存并重启。共享库必须原子替换。

在单独初始化的 Bench console 执行 runpy.run_path("/absolute/path/to/tests/report_acceleration_check.py")["compare"](company, from_date, to_date) 进行只读对照。日期使用 YYYY-MM-DD。测试在当前进程短暂切换开关，避免在 Web 处理器中执行。
