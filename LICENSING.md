# Licensing boundary / 许可边界

This repository is a downstream offline voice-box distribution based on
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

## Data, trained assets and model packages / 数据、训练资产与模型包

The AGPL-3.0 license is a software license. It is not the preferred license for
speech recordings, datasets, annotations, trained wake-word assets or signed
model packages. Those assets therefore use a separate layered policy.

AGPL-3.0 是软件许可证，不适合直接作为语音数据、标注语料、训练资产和模型包的
许可。本项目将这些资产单独分层授权。

### Current repository state / 当前仓库状态

At the time of writing, this repository does **not** contain a training dataset,
raw voice corpus or trained wake-word model package. The rules below define the
boundary for future project-created assets and for third-party data used by the
project.

当前仓库不包含训练数据集、原始语音语料或训练后的唤醒词模型包。以下规则用于
约束未来由项目创建的数据资产，以及项目使用的第三方数据。

### Public evaluation and test data / 公开评估与测试数据

Small project-created evaluation corpora, command/test utterances, ASR-error
comparison tables and other non-sensitive structured test data are intended to
be published under:

```text
CDLA-Permissive-2.0
```

unless a directory or file states a different license. Where the material is
primarily audio examples or documentation-like content rather than structured
data, the project may instead use:

```text
CC-BY-4.0
```

The purpose of this layer is reproducibility: users should be able to evaluate
and compare the system without receiving the full training asset base.

小规模项目自创评估语料、命令/测试句、ASR 误识别对照表和其他不含敏感信息的
结构化测试数据，默认计划采用 `CDLA-Permissive-2.0`；如果材料主要是音频示例或
文档类内容，则可采用 `CC-BY-4.0`。公开这一层的目的是让社区能够复现评测，
而不是公开完整训练壁垒。

### Full training corpora / 完整训练语料

Full voice-training corpora, accent-adaptation data, complete ASR-error corpora
and custom wake-word training data are **not open data** by default. They may be
kept private and licensed only under a separate commercial license.

完整语音训练语料、口音适配数据、完整 ASR 误识别语料和自定义唤醒词训练数据
默认不是开放数据。它们可以保持私有，并仅通过单独商业许可授权。

The commercial offering is not merely a copy of the raw files. It may include
the data collection methodology, annotation system, training recipe, evaluation
harness, wake-word model package, package signature and support. This boundary
is intentional: open enough material is published to validate the product, while
the complete training asset base remains a commercial asset.

商业授权的对象不只是原始文件，还可能包括采集规范、标注体系、训练方法、评测
工具、唤醒词模型包、签名机制和技术支持。这个边界是有意设计的：公开足以证明
系统能力的测试材料，同时保留构成训练壁垒的完整数据。

### Trained wake-word/model packages / 训练后的唤醒词与模型包

A trained KWS/wake-word package is a separate artifact from the dataset used to
train it. Such a package may include model weights, audio prompts, metadata,
license information and a cryptographic signature. Its license is independent
of the upstream speech toolkit license and must be stated inside the package.

训练后的 KWS/唤醒词包是与训练数据不同的独立资产。它可以包含模型权重、提示音、
元数据、许可信息和加密签名。其许可独立于上游语音工具包许可证，并应在模型包
内明确声明。

Custom wake words, brand voices and signed commercial model packages are intended
to be commercial licensed assets. Open-source preset wake phrases may be provided
for evaluation, but users should not assume that a text configuration file alone
creates a valid acoustic wake-word model.

自定义唤醒词、品牌音色和签名商业模型包计划作为商业授权资产。开源版可以提供
经过验证的预设唤醒词用于评估，但用户不应认为仅修改文本配置就能得到可靠的
声学唤醒词模型。

### Privacy and consent / 隐私与授权同意

A copyright license does not replace consent. Voice recordings may contain
personal information or biometric voiceprint information. Before recording,
publishing or using a person's voice for training, the project must obtain
appropriate informed consent and keep provenance/withdrawal records.

版权许可不能替代授权同意。语音录音可能包含个人信息或声纹等生物识别信息。
项目在录制、公开或使用他人声音训练前，必须取得适当的知情同意，并保存来源、
授权范围和撤回记录。

Do not publish recordings of users, family members, coworkers or bystanders
unless they have explicitly consented to that publication. Privacy-sensitive
audio should be excluded from public corpora even when the speaker allows use
for private model training.

除非当事人明确同意公开，否则不得公开发布用户、家庭成员、同事或旁观者的录音。
即使说话人允许将声音用于私有模型训练，也不代表可以把隐私敏感音频放入公开语料。

### Third-party data / 第三方数据

Third-party datasets, pretrained ASR/KWS models, pronunciation lexicons and
audio samples retain their own licenses. This repository does not relicense
them. Before mixing data sources, record the source, license, consent status,
redistribution rights and whether share-alike or use restrictions may affect
derived datasets or trained assets.

第三方数据集、预训练 ASR/KWS 模型、发音词典和音频样本保留其原有许可证。本仓库
不对其重新授权。混合数据来源前，必须记录来源、许可、授权状态、再分发权利，
以及 share-alike 或使用限制是否会影响衍生数据集或训练资产。

### Practical default / 实务默认规则

Unless a future asset directory states otherwise:

```text
small public evaluation/test data  → CDLA-Permissive-2.0
audio/docs examples                 → CC-BY-4.0
full training corpora               → proprietary/commercial license
custom wake-word/model packages     → commercial license + package signature
third-party assets                  → original upstream licenses
```

除非未来的数据目录另有声明，默认边界如上。任何与此不同的授权都必须在对应
目录的 `LICENSE`、`DATA_LICENSE` 或 `NOTICE` 文件中明确写出。

## Practical note

The license boundary documented here is a repository-manifest clarification,
not legal advice. If a downstream product needs a different licensing structure,
keep the boundary explicit in the product documentation and request commercial
permission through the upstream issue tracker before closed-source use.
