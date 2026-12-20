# 工具链重建

在 AtlanageOS 根目录运行。`--out build` 指定输出目录。运行时、编译器和自举输入分开存放。

```powershell
python -B -X utf8 tools/check.py --verify-only
python -B -X utf8 -u toolchain/engineering/runtime_candidate.py --out build
python -B -X utf8 -u toolchain/engineering/candidate.py --out build
```

`runtime_candidate.py` 构建应用运行时 `atl_rt.obj`。`candidate.py` 使用自举运行时 `atl_rt_boot.obj` 生成 `candidate.exe`。追加 `--converge` 比较相邻两代的构建结果。

`tools/check_host_edges.py`、`tools/check_native.py` 和 `tools/check_boot.py` 支持 `--cc` 指定待测编译器。

[工具链文件与校验](../../docs/BASELINE.md) · [裸机目标](../../docs/FREESTANDING.md)
