# Run from the repository root:  make -f training/Makefile <target>
PY ?= python
DB ?= data/omni.db
.PHONY: synth export scrub-check train-verifier train-s1 train-mini eval-gates
synth:
	$(PY) -m training.synth.generate_cases --n 500
export:
	$(PY) -m training.export.export_verifier --db $(DB)
	$(PY) -m training.export.export_s1 --db $(DB)
	$(PY) -m training.export.export_trajectories --db $(DB)
	$(PY) -m training.export.datacard training/data/verifier training/data/s1 training/data/trajectories
train-verifier:
	$(PY) -m training.train.train_lora --config training/train/configs/verifier.yaml --out training/runs/verifier
train-s1:
	$(PY) -m training.train.train_lora --config training/train/configs/s1.yaml --out training/runs/s1
train-mini:
	$(PY) -m training.train.train_lora --config training/train/configs/mini.yaml --out training/runs/mini
