PY ?= .venv/bin/python

.PHONY: setup fetch audit report test site-data site-check all compose-audit compose-test compose-fetch compose-gpu compose-kvm train-sft eval-sft counterfactual oracle l3 l3-base l3-granite l3-515 sub1b-report clean

setup: .venv
.venv:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt

fetch:
	./scripts/fetch_artifacts.sh

audit:
	$(PY) -m r1audit.build_audit
	$(PY) -m r1audit.dataset_audit
	$(PY) -m r1audit.gguf_audit
	$(PY) -m r1audit.timing_audit
	$(PY) -m r1audit.lock_oracle

report:
	$(PY) -m r1audit.report

test:
	$(PY) -m pytest

site-data:
	$(PY) scripts/build_site_data.py

site-check:
	$(PY) scripts/check_site.py

all: audit report test

compose-audit:
	docker compose up --build audit report

compose-test:
	docker compose run --rm test

compose-fetch:
	docker compose --profile fetch run --rm fetch

compose-gpu:
	docker compose --profile gpu run --rm gpu

compose-kvm:
	docker compose --profile kvm run --rm kvm

train-sft:
	$(PY) -m r1audit.train_sft

eval-sft:
	$(PY) -m r1audit.eval_hf --model runs/sft-minicpm5-2b/merged --tag sft --split test

counterfactual:
	$(PY) -m r1audit.counterfactual

oracle:
	$(PY) -m r1audit.lock_oracle
	$(PY) -m r1audit.oracle_check

l3:
	SURGEON_VMLINUZ=artifacts/kernel/vmlinuz-7.0.0-44-generic \
	SURGEON_VERIFIER_INITRD=artifacts/kernel/verifier-initramfs.cpio.gz \
	$(PY) -m r1audit.l3_verify results/model_eval_sft_test.jsonl test l3_sft_test.json

l3-base:
	SURGEON_VMLINUZ=artifacts/kernel/vmlinuz-7.0.0-44-generic \
	SURGEON_VERIFIER_INITRD=artifacts/kernel/verifier-initramfs.cpio.gz \
	$(PY) -m r1audit.l3_verify results/model_eval_q4_base_test.jsonl test l3_q4_base_test.json
	SURGEON_VMLINUZ=artifacts/kernel/vmlinuz-7.0.0-44-generic \
	SURGEON_VERIFIER_INITRD=artifacts/kernel/verifier-initramfs.cpio.gz \
	$(PY) -m r1audit.l3_verify results/bf16_base_test.jsonl test l3_bf16_base_test.json

l3-granite:
	SURGEON_VMLINUZ=artifacts/kernel/vmlinuz-7.0.0-44-generic \
	SURGEON_VERIFIER_INITRD=artifacts/kernel/verifier-initramfs.cpio.gz \
	$(PY) -m r1audit.l3_verify results/sub1b_granite4-350m_test.jsonl test l3_granite4-350m_test.json native

CACHE_515 ?= $(HOME)/.cache/ring-minus-one-audit/linux-5.15.0-185

l3-515:
	CACHE_DIR=$(CACHE_515) ./l3/fetch_515.sh
	. $(CACHE_515)/env.sh && $(PY) -m r1audit.l3_verify --reference test l3_ref_test_515.json
	. $(CACHE_515)/env.sh && $(PY) -m r1audit.l3_verify results/model_eval_sft_test.jsonl test l3_sft_test_515.json

sub1b-report:
	$(PY) -m r1audit.sub1b_report

clean:
	rm -rf .pytest_cache fig/*.png results/summary.json results/tables.md
