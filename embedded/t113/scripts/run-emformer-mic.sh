#!/bin/sh
export LD_LIBRARY_PATH=/opt/sherpa/lib
exec /opt/ncnn/sherpa-ncnn-alsa \
  /opt/model-emformer-zh-int8/tokens.txt \
  /opt/model-emformer-zh-int8/encoder_jit_trace-pnnx.ncnn.int8.param \
  /opt/model-emformer-zh-int8/encoder_jit_trace-pnnx.ncnn.int8.bin \
  /opt/model-emformer-zh-int8/decoder_jit_trace-pnnx.ncnn.param \
  /opt/model-emformer-zh-int8/decoder_jit_trace-pnnx.ncnn.bin \
  /opt/model-emformer-zh-int8/joiner_jit_trace-pnnx.ncnn.int8.param \
  /opt/model-emformer-zh-int8/joiner_jit_trace-pnnx.ncnn.int8.bin \
  plughw:1,0 \
  2 greedy_search
