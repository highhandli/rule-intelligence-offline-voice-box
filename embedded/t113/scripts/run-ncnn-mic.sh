#!/bin/sh
export LD_LIBRARY_PATH=/opt/sherpa/lib
exec /opt/ncnn/sherpa-ncnn-alsa \
  /opt/model-ncnn/tokens.txt \
  /opt/model-ncnn/encoder_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/encoder_jit_trace-pnnx.ncnn.bin \
  /opt/model-ncnn/decoder_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/decoder_jit_trace-pnnx.ncnn.bin \
  /opt/model-ncnn/joiner_jit_trace-pnnx.ncnn.param \
  /opt/model-ncnn/joiner_jit_trace-pnnx.ncnn.bin \
  plughw:1,0 \
  2 greedy_search
