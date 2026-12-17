#!/bin/sh
if [ -z "$1" ]; then
  echo "Usage: $0 /path/to/input.wav [num_threads]"
  exit 1
fi
THREADS=${2:-2}
export LD_LIBRARY_PATH=/opt/sherpa/lib
exec /opt/ncnn/sherpa-ncnn \
  /opt/model-ncnn/tokens.txt \
  /opt/model-ncnn/encoder_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/encoder_jit_trace-pnnx.ncnn.bin \
  /opt/model-ncnn/decoder_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/decoder_jit_trace-pnnx.ncnn.bin \
  /opt/model-ncnn/joiner_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/joiner_jit_trace-pnnx.ncnn.bin \
  "$1" "$THREADS" greedy_search
