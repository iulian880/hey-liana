import yaml
def f(d, w, truth=False, cut="random", pen=1.0): return {"features_dir": d, "sampling_weight": w, "penalty_weight": pen, "truth": truth, "truncation_strategy": cut, "type": "mmap"}
c = {"window_step_ms": 10, "train_dir": "trained/hey_liana", "features": [
    f("feat/yes", 2.0, True, "truncate_start"), f("feat/no", 3.0, False, "truncate_start"), f("feat/ro", 5.0),
    f("data/speech", 9.0), f("data/dinner_party", 9.0), f("data/no_speech", 5.0),
    f("data/dinner_party_eval", 0.0, False, "split"), f("feat/ro_eval", 0.0, False, "split")],
  "training_steps": [16000, 6000], "positive_class_weight": [1, 1], "negative_class_weight": [20, 20], "learning_rates": [.001, .0002], "batch_size": 128,
  "time_mask_max_size": [5, 0], "time_mask_count": [1, 0], "freq_mask_max_size": [5, 0], "freq_mask_count": [1, 0],
  "eval_step_interval": 500, "clip_duration_ms": 1500, "target_minimization": .9, "minimization_metric": None, "maximization_metric": "average_viable_recall"}
yaml.safe_dump(c, open("training_parameters.yaml", "w"))
