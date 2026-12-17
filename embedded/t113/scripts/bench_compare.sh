#!/bin/sh

run_zip() {
	wav=$1
	tag=$2
	/usr/bin/time -v -o /tmp/bench-time env LD_LIBRARY_PATH=/opt/sherpa/lib /opt/ncnn/sherpa-ncnn \
		/opt/model-ncnn/tokens.txt \
		/opt/model-ncnn/encoder_jit_trace-pnnx.ncnn.param \
		/opt/model-ncnn/encoder_jit_trace-pnnx.ncnn.bin \
		/opt/model-ncnn/decoder_jit_trace-pnnx.ncnn.param \
		/opt/model-ncnn/decoder_jit_trace-pnnx.ncnn.bin \
		/opt/model-ncnn/joiner_jit_trace-pnnx.ncnn.param \
		/opt/model-ncnn/joiner_jit_trace-pnnx.ncnn.bin \
		"$wav" 2 greedy_search >/tmp/bench-out 2>/tmp/bench-err
	echo "=== zipformer $tag ==="
	grep -E '^(text:|Elapsed seconds:|Real time factor)' /tmp/bench-out
	grep -E 'User time|System time|Maximum resident|Elapsed \(wall' /tmp/bench-time
}

run_emf() {
	wav=$1
	tag=$2
	/usr/bin/time -v -o /tmp/bench-time env LD_LIBRARY_PATH=/opt/sherpa/lib /opt/ncnn/sherpa-ncnn \
		/opt/model-emformer-zh-int8/tokens.txt \
		/opt/model-emformer-zh-int8/encoder_jit_trace-pnnx.ncnn.int8.param \
		/opt/model-emformer-zh-int8/encoder_jit_trace-pnnx.ncnn.int8.bin \
		/opt/model-emformer-zh-int8/decoder_jit_trace-pnnx.ncnn.param \
		/opt/model-emformer-zh-int8/decoder_jit_trace-pnnx.ncnn.bin \
		/opt/model-emformer-zh-int8/joiner_jit_trace-pnnx.ncnn.int8.param \
		/opt/model-emformer-zh-int8/joiner_jit_trace-pnnx.ncnn.int8.bin \
		"$wav" 2 greedy_search >/tmp/bench-out 2>/tmp/bench-err
	echo "=== emformer-int8 $tag ==="
	grep -E '^(text:|Elapsed seconds:|Real time factor)' /tmp/bench-out
	grep -E 'User time|System time|Maximum resident|Elapsed \(wall' /tmp/bench-time
}

run_zip /opt/voice48-crop.wav voice
run_emf /opt/voice48-crop.wav voice
run_zip /opt/model-emformer-zh-int8/test_wavs/0.wav test0
run_emf /opt/model-emformer-zh-int8/test_wavs/0.wav test0
