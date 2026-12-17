# Licensing boundary / 许可边界

This repository is a downstream offline voice-gateway distribution based on
`highhandli/rule-intelligence`, implementation `implementations/devin_r7`.

## AGPL-3.0 scope

The following parts are under **GNU Affero General Public License v3.0**
(`LICENSE`):

- upstream `rule-intelligence` code preserved under `implementations/`;
- downstream modifications to `implementations/devin_r7`;
- voice-gateway integration code that is combined with the rule engine,
  including the `embedded/t113/voice_control/` adapter where it imports and
  executes `ruleintel` in-process;
- unless a file explicitly states otherwise, project-created deployment glue
  in `embedded/t113/` that forms part of the same integrated gateway program.

Commercial closed-source use of the rule-engine scope requires a separate
commercial license. To request one, leave a message in the upstream issue
tracker:

```text
https://github.com/highhandli/rule-intelligence/issues
```

This follows the licensing approach of the upstream `rule-intelligence`
repository.

## External components not relicensed here

The following external components retain their own upstream licenses and are
**not** relicensed by this repository:

- sherpa-ncnn and sherpa-onnx;
- ncnn and onnxruntime;
- ALSA/libasound;
- speech-model files and tokenizer/model weights;
- Linux kernel modules and board vendor firmware;
- any future KWS, TTS, MQTT, GPIO or Home Assistant integration component.

This repository intentionally does **not** redistribute those external binaries
or model weights. It contains scripts, configuration, documentation and
integration glue that may invoke them when separately installed.

Users are responsible for complying with each external component's own license
when obtaining or redistributing that component.

## Book text and figures

The upstream `book/` text and figures remain copyright reserved by their
authors as stated in the upstream README. They are published for reading and
citation, not licensed for reuse.

## Practical note

The license boundary documented here is a repository-manifest clarification,
not legal advice. If a downstream product needs a different licensing structure,
keep the boundary explicit in the product documentation and request commercial
permission through the upstream issue tracker before closed-source use.
