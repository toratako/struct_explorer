# TDXデータの再生成とABI表

[READMEの解析環境](../../README.md#解析環境)を準備し、以下のコマンドはリポジトリのルートで実行する。

## ソースと依存ヘッダー

TDX 2.0の例では、タグ `TDX_MODULE_2.0.20` のソースを `./tdx-module` に置く。依存する [ICP 1.0.1](https://github.com/intel/cryptography-primitives/tree/v1.0.1) の `include/` を、ソース内の `libs/ipp/cryptography-primitives-1.0.1/include/` に用意する。解析にはICPのビルドは不要。

```sh
python tools/indexer/cli.py ./tdx-module \
  --config tools/indexer/profiles/tdx-2.0.json --json
```

TDX 1.5にはタグ `TDX_MODULE_1.5.36` と `tdx-1.5.json` を使い、同じICPヘッダーを用意する。各版のcommitはプロファイルの `source_revision` に記録している。版を更新するときは、この値と `proj_defs.mk` に対応するマクロ定義を更新する。2.0のTPAハッシュは `BUILD.md` の値を `tools/tpa_hash_parser.py` で変換したものを使う。

## ABI表

Intel配布のABI表は再配布条件のため同梱せず、アプリのローダーにも登録していない。解析・表示コードは将来の検討用に残している。
