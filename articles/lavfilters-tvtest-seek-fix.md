---
title: "【TVTest】チャンネル切替のブロックノイズを直す：LAV Filters 0.83 に消された修正を再適用して配布した話"
emoji: "📺"
type: "tech"
topics: ["tvtest", "lavfilters", "windows", "動画"]
published: false
---

こんにちは。プログラミング初心者の暇人（年金生活者）です。

TVTest でテレビを見ていて、チャンネルを切り替えた直後に画面がモザイク状に崩れる——いわゆる「ブロックノイズ」が気になっていました。

調べると、LAV Filters の Nightly ビルドには一度これを改善する修正が入ったものの、数版あとで取り消されていました。0.83 のソースにも入っていません。

そこで 0.83 にその修正を再適用してビルドし、GitHub Actions で自動ビルド・配布するところまでやりました。「インストールしたらすぐ使える」ように初回の既定値も入れています。BFRC（Bluesky Frame Rate Converter）と組み合わせるときのハマりどころもまとめます。

![ブロックノイズのテレビがきれいな画面に変わるイラスト](/images/lavfilters-tvtest-seek-fix-top.png)

## 消されていた修正 aab883b

TVTest でチャンネルを切り替えた直後やシークの直後、画面の一部が四角いブロック状に崩れることがあります。

LAV Filters の Nightly ビルドをさかのぼると、0.70.2-83 にこんなコミットがありました。

> aab883b — Flush data out of the decoder in NewSegment instead of discarding it

ところが、0.70.2-88 ではこれが revert（e7f016b）されています。理由はコミットメッセージに書かれておらず、0.83 のソースにも残っていません。

## 何をしている修正か

動画のデコーダは、チャンネル切替やシークのときに「NewSegment」という合図を受け取ります。0.83 の LAVVideo は、ここで `PerformFlush()` を呼んでデコーダの中身を捨ててしまいます。

再適用する aab883b の考え方はこうです。

- フラッシュの直後でなければ、捨てる前に `m_Decoder.EndOfStream()` で残っているデータを吐き出させる
- そのうえで `PerformFlush()` でデコーダをリセットする
- 直前にフラッシュしたばかりのときは二重にやらない（`m_bFlushed` フラグで見分ける）

「破棄して終わり」から「吐き出してからリセット」に変わるので、切替の瞬間に崩れるブロックが減る、という仕組みです。

## 0.83 に再適用した差分

変更は `decoder/LAVVideo/LAVVideo.cpp` と `LAVVideo.h` の 2 ファイル、12 行追加・7 行削除です。

| 関数 | 0.83（変更前） | 再適用後 |
|---|---|---|
| `EndFlush()` | DVD のときだけ `PerformFlush()` | 常に `PerformFlush()`。末尾で `m_bFlushed = TRUE` |
| `NewSegment()` | 無条件に `PerformFlush()` | フラッシュ直後でなければ `EndOfStream()` → `PerformFlush()` |
| `Receive()` | — | `m_bFlushed = FALSE` に戻す |
| メンバ | — | `BOOL m_bFlushed = FALSE` を追加 |

コードの要点だけ抜き出すとこうです。

```cpp
// LAVVideo.cpp: NewSegment()
// If this call is not directly following a flush anyway..
if (m_bFlushing == FALSE && m_bFlushed == FALSE) {
    // Ensure all previous data is flushed out of the decoder
    m_Decoder.EndOfStream();

    // and reset the decoder
    PerformFlush();
}
```

```cpp
// LAVVideo.cpp: EndFlush()
PerformFlush();

HRESULT hr = __super::EndFlush();

if (m_pCCOutputPin)
    m_pCCOutputPin->DeliverEndFlush();
m_bFlushing = FALSE;
m_bFlushed = TRUE;

return hr;
```

## 配布物の構成: 自作は LAVVideo.ax だけ

最初は ffmpeg も含めて全部を MinGW で自前ビルドして同梱していました。ところが、この ffmpeg の DLL は MSYS2 の MinGW ランタイム（`libgcc_s_*.dll` / `libwinpthread-1.dll` / `libz-1.dll`）に動的依存していて、BFRC の登録やグローバルモードの操作時にエラーを起こしました。

そこで `-static` で再ビルドして依存をなくしたのですが、今度は gcc 16.2 で静的リンクした `avformat-lav-63.dll` が、解放時（DllMain の PROCESS_DETACH）に abort（例外コード 0x40000015）することを小さな C のテストで確かめました。公式 0.83 の DLL では起きません。libwinpthread を静的リンクしたことによる、スレッド終了まわりの問題と見ています。

そこで配布物は、次の混成構成にしました。

- **自作**: `LAVVideo.ax`（パッチ入り）… 1 ファイル
- **公式 0.83 のまま**: ほかの 11 ファイル（LAVAudio.ax / LAVSplitter.ax / ffmpeg の DLL 6 本 / libbluray.dll / IntelQuickSyncDecoder.dll / LAVFilters.Dependencies.manifest）

ffmpeg のサブモジュールは公式と同じタグ（`599d3a14`）なので、自作の LAVVideo.ax と公式 DLL はそのまま組み合わせて動きます。

## BFRC と組み合わせる: DXVA2 native では YADIF が効かない

BFRC は、60fps の映像を 100fps などに補間してなめらかに見せるソフトです。私の環境では LAV Filters と BFRC を組み合わせているのですが、いくつかハマりました。

1. **インストールすると BFRC のグローバルモードが外れる**。BFRC のグローバルモードは LAV Video の CLSID を占有して、デコーダとして LAVVideo.ax を読み込みます。LAV のインストーラはこの CLSID を LAV 側に書き戻すため、インストール後に BlueskyFRCUtil で「グローバルモードを有効にする」を押し直す必要があります。zip を差し替えるだけなら登録は変わりません。
2. **映像がカクつく**。BFRC のグローバルモードを一時 OFF にすると収まりました。BFRC の補間側が原因で、100Hz のモニタに対して 59.94/60fps 出力が整数倍でない（100 ÷ 59.94 ≒ 1.67）ことも一因でした。60Hz モードでも切り分けています。
3. **CM はなめらかなのに、番組本編で人物の動きが不自然**。LAV Video の Hardware Acceleration が `DXVA2 (native)` になっていたのが原因でした。LAVVideo は DXVA2/D3D11 の GPU サーフェス上のフレームにはソフトウェアデインターレース（YADIF）をかけずに素通しします。ハードウェアデインターレースは CUVID（NVIDIA）と QuickSync（Intel）専用で、AMD の DXVA2 では使えません。そのため BFRC にはインターレースのまま渡っていました。

**`DXVA2 (copy-back)` に変える**と直りました。copy-back ではフレームが CPU 側に戻るので YADIF が効き、60p のプログレッシブ映像として BFRC に渡ります。BFRC の統計も `InputFrameType: Progressive` / `InputFrameRate: 60 fps` / `OutputFrameRate: 100 fps` になり、100Hz でもなめらかに動くようになりました。

その後、フルスクリーン切替時の軽い引っかかりを抑えるため、BFRC の `ZeroCopyMode` を 0、TVTest のレンダラを `EVR Custom Presenter`、`AdjustFrameRate` を `no` に変えています。NicoJK の描画も `timerInterval` を `-10000`（100Hz で 100fps 描画）から `-5000`（50fps）に下げて落ち着きました。

## 「インストールしたらすぐ使える」初回既定値

LAV Video の初期設定は「ハードウェアアクセラレーションなし（ソフトウェアデコード）」「デインターレースなし」です。TVTest の既定も「デインターレースしない」なので、素のままだと copy-back + YADIF は効きません。

そこで、インストーラの初回インストール時だけ、推奨値をレジストリに書き込むようにしました。

- `HKCU\Software\LAV\Video\HWAccel` の `HWAccel` = `3`（DXVA2 copy-back）
- `HKCU\Software\LAV\Video` の `SWDeintMode` = `1`（YADIF）

既存の設定は上書きしません（Inno Setup の `createvalueifdoesntexist`）。BFRC は使いたい人だけが使う前提で、必須にはしていません。

## GitHub Actions で自動ビルドする

配布は GitHub のフォーク（[cocoa3j21/LAVFilters](https://github.com/cocoa3j21/LAVFilters)）の Releases で行っています。ライセンスは元と同じ GPL v2 です。

ビルドは GitHub Actions で自動化しています。流れは次のとおりです。

1. 上流（Nevcairiel/LAVFilters）の最新タグと比べる
2. x86 と x64 を並行してビルドする（MSYS2 での FFmpeg ビルド → MSBuild で LAVVideo.ax）
3. Inno Setup でインストーラ（exe）を作る
4. x86 zip / x64 zip / exe の 3 本を Release に添付する

タグを push すると走るほか、毎週月曜の 3:00 UTC に上流のタグを確認して、変わっていればビルドします。

公開した [v0.83-tvtest-seek-fix.3](https://github.com/cocoa3j21/LAVFilters/releases/tag/v0.83-tvtest-seek-fix.3) は、x86 zip が 11,586,975 バイト、x64 zip が 12,205,169 バイト、exe が 17,773,434 バイトです。zip はどちらも 16 ファイル（12 の実行ファイル＋LICENSE＋README＋install.cmd＋uninstall.cmd）入りです。

### CI でハマった: libatomic の分離

タグ v0.83-tvtest-seek-fix.3 を最初に作ったとき、CI が失敗しました。FFmpeg の configure が `ERROR: gnutls not found using pkg-config` で止まり、`avconfig.h` が生成されない、という症状です。

原因は MSYS2 の gcc 16.2.0-9 で、`libatomic.a` が gcc 本体から `mingw-w64-*-libatomic` パッケージに切り離されたことでした。同梱の gnutls の pkg-config ファイルが `-latomic` を要求するため、静的リンクに失敗していました。ワークフローの MSYS2 インストールリストに `libatomic` を足して解決しています。パッケージの構成変更に CI が引っかかった、いい例でした。

## 入手方法と注意

[Releases](https://github.com/cocoa3j21/LAVFilters/releases/tag/v0.83-tvtest-seek-fix.3) から次の 3 本のどれかを入手できます。

- **インストーラ（exe）**: 管理者として実行してインストールし、TVTest で「LAV Video Decoder」を選ぶだけです。初回インストール時に推奨既定値（DXVA2 copy-back + YADIF）が入ります。
- **zip**: 管理者として `install.cmd` を実行します。zip は設定を書き込まないので、LAV Video Configuration で Hardware Acceleration = DXVA2 copy-back、Software Deinterlacing = YADIF を選んでください。
- **BFRC を使う場合**: インストール後に BlueskyFRCUtil で「グローバルモードを有効にする」を押し直してください。

注意点:

- 実験的なビルドです。自己責任でお使いください。
- バイナリは未署名（Authenticode 署名なし）です。
- ライセンスは GNU GPL v2 です（同梱の LICENSE）。
- バージョン表示は 0.83.0 のままです。CI がタグのない shallow clone でビルドするため、ビルド番号が 0 になります。

## 何が分かっていないか

- aab883b が revert された理由は、コミットメッセージになく分かりません。他のプレイヤーや他の環境での副作用も未検証です。
- フルスクリーン切替時の一瞬のラグの根本原因は分かっていません（EVR と BFRC の再初期化、NicoJK の描画リソースの再作成による一過性と見ています）。
- プラグインを切り替えたあとに残像のように見えることがありましたが、TVTest を再起動すると直りました。原因は不明です。
- 30p 入力（25p/30p (Film)）にしたときの 100Hz 同期は未検証です。
- 検証したのは、Windows 11 / TVTest 0.10.0 / BFRC 5.2.2 / Radeon RX 560 / Ryzen 5 5600G / 1920x1080 @ 100Hz の 1 環境です。

## おわりに

- フォーク: [cocoa3j21/LAVFilters](https://github.com/cocoa3j21/LAVFilters)
- 配布物: [v0.83-tvtest-seek-fix.3](https://github.com/cocoa3j21/LAVFilters/releases/tag/v0.83-tvtest-seek-fix.3)

読んで面白ければ、[Buy Me a Coffee](https://www.buymeacoffee.com/cocoa3j21) から支援いただけます。
