#!/bin/sh
if [ -z "$1" ]; then
  echo "Usage: $0 /path/to/input.wav [num_threads]"
  exit 1
fi
THREADS=${2:-2}
export LD_LIBRARY_PATH=/opt/sherpa/lib
exec /opt/ncnn/sherpa-ncnn \
  /opt/model-emformer-zh-int8/tokens.txt \
  /opt/model-emformer-zh-int8/encoder_jit_trace-pnnx.ncnn.int8.param \
  /opt/model-emformer-zh-int8/encoder_jit_trace-pnnx.ncnn.int8.bin \
  /opt/model-emformer-zh-int8/decoder_jit_trace-pnnx.ncnn.param \
  /opt/model-emformer-zh-int8/decoder_jit_trace-pnnx.ncnn.bin \
  /opt/model-emformer-zh-int8/joiner_jit_trace-pnnx.ncnn.int8.param \
  /opt/model-emformer-zh-int8/joiner_jit_trace-pnnx.ncnn.int8.bin \
  "$1" "$THREADS" greedy_search
