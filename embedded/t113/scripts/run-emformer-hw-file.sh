#!/bin/sh
# Offline file recognition with conv-emformer int8 + hotwords + wide beam.
# Requires the hotword-capable sherpa-ncnn binary (>= 2.1.x) at
# /opt/ncnn/sherpa-ncnn-hw — built by the GitHub Actions workflow
# build-sherpa-ncnn-armv7.yml in this repo.
#
# Usage: run-emformer-hw-file.sh input.wav [num_threads]

MODEL_DIR=/opt/model-emformer-zh-int8
HOTWORDS_FILE=${HOTWORDS_FILE:-/opt/hotwords.txt}
HOTWORDS_SCORE=${HOTWORDS_SCORE:-3.0}
BEAM_PATHS=${BEAM_PATHS:-8}
THREADS=${2:-2}

export LD_LIBRARY_PATH=/opt/sherpa/lib

exec /opt/ncnn/sherpa-ncnn-hw \
  "$MODEL_DIR/tokens.txt" \
  "$MODEL_DIR/encoder_jit_trace-pnnx.ncnn.int8.param" \
  "$MODEL_DIR/encoder_jit_trace-pnnx.ncnn.int8.bin" \
  "$MODEL_DIR/decoder_jit_trace-pnnx.ncnn.param" \
  "$MODEL_DIR/decoder_jit_trace-pnnx.ncnn.bin" \
  "$MODEL_DIR/joiner_jit_trace-pnnx.ncnn.int8.param" \
  "$MODEL_DIR/joiner_jit_trace-pnnx.ncnn.int8.bin" \
  "$1" \
  "$THREADS" \
  modified_beam_search \
  "$HOTWORDS_FILE" \
  "$HOTWORDS_SCORE"
