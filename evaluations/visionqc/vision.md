# VisionQC inspection evaluation (synthetic fabric)

Run 2026-12-23T04:48:58+00:00 on macOS-26.6-arm64-arm-64bit, 10 CPUs. Model `patchcore-r18-c40b7659ec`: PatchCore (Roth et al. 2022), layers 2 and 3, 3x3 neighbourhood, greedy coreset; backbone ResNet-18 v1, ImageNet (ONNX model zoo, converted from MXNet) (Apache-2.0), not retrained. Fitted on 120 good images in 10.2 s; memory bank of 2000 patches from 94,080.

**Every image is generated** by `garmentos_demo_data.fabric` (seed 7): two textures, five painted defect kinds. Neither detector has seen a real fabric photograph, and these numbers do not predict results on one. Thresholds were set on the validation split. The test split was also scored once during a feasibility check, with the same default settings; the settings were then chosen on validation only (2x2 tiling and a 5,000-patch bank were tried and scored lower).

## Test split (72 good, 72 defective; rolls not seen in fitting)

| Measure | PatchCore | Baseline (local statistics) |
|---|---|---|
| Image AUROC | 0.846 | 0.807 |
| Average precision (PR-AUC) | 0.881 | 0.851 |
| Pixel AUROC (painted masks) | 0.939 | 0.762 |
| Defects caught (review or reject) | 98.6% | 94.4% |
| False accept rate (defect passed) | 1.4% | 5.6% |
| False reject rate (good proposed for rejection) | 5.6% | 0.0% |
| Good images sent to a person | 66.7% | 66.7% |
| Precision of what was flagged | 57.7% | 58.6% |

Thresholds (PatchCore): review from 0.911, propose rejection from 1.362; set to catch 95.0% of validation defects and to propose rejecting no good validation image.

### By defect kind (test, 12 or more images each, against all good test images)

| Defect | PatchCore AUROC | PatchCore caught | Baseline AUROC | Baseline caught |
|---|---|---|---|---|
| hole | 1.000 | 100.0% | 0.999 | 100.0% |
| stain | 0.866 | 100.0% | 0.925 | 100.0% |
| broken yarn | 0.701 | 91.7% | 0.534 | 66.7% |
| slub | 0.725 | 100.0% | 0.659 | 100.0% |
| oil spot | 0.850 | 100.0% | 0.764 | 100.0% |

### By texture (test, one set of thresholds for both)

| Texture | Detector | AUROC | Defects caught | Good accepted automatically | Good sent to a person | Good proposed for rejection |
|---|---|---|---|---|---|---|
| jersey | PatchCore | 0.933 | 100.0% | 0.0% | 94.4% | 5.6% |
| plain | PatchCore | 0.833 | 97.2% | 55.6% | 38.9% | 5.6% |
| jersey | Baseline | 0.792 | 100.0% | 0.0% | 100.0% | 0.0% |
| plain | Baseline | 0.849 | 88.9% | 66.7% | 33.3% | 0.0% |

The two textures share thresholds, and good jersey scores higher than good plain weave, so the shared line sends good jersey to a person far more often. Fitting each fabric article on its own, with its own thresholds, is the obvious next step and is not built.

### Threshold sensitivity (PatchCore, test): review threshold scaled

| Review threshold x | Defects caught | Defects passed | Good sent to a person |
|---|---|---|---|
| 0.8 | 100.0% | 0.0% | 94.4% |
| 0.9 | 100.0% | 0.0% | 94.4% |
| 1.0 | 98.6% | 1.4% | 66.7% |
| 1.1 | 88.9% | 11.1% | 54.2% |
| 1.2 | 83.3% | 16.7% | 34.7% |

## Unseen texture (twill; 12 good, 12 defective)

PatchCore AUROC 0.722, good images proposed for rejection 100.0%, sent to a person 0.0%. Baseline AUROC 0.847, proposed for rejection 0.0%. A model fitted on jersey and plain weave does not know twill; a new fabric needs its own good images and thresholds.

## Altered test images (same thresholds)

| Change | Refused by the image check | PatchCore AUROC | PatchCore good proposed for rejection | Baseline AUROC |
|---|---|---|---|---|
| blur (Gaussian, sigma 1.5 px) | 100.0% | 0.802 | 100.0% | 0.791 |
| noise (sigma 0.05) | 0.0% | 0.786 | 38.9% | 0.807 |
| brighter (x1.25) | 0.0% | 0.816 | 15.3% | 0.633 |
| darker (x0.75) | 0.0% | 0.831 | 1.4% | 0.802 |
| uneven light (x0.75 to x1.25 across) | 0.0% | 0.814 | 11.1% | 0.723 |

## Speed

Whole inspection of one 256 x 256 image (decode, image check, features, score, heat map): p50 12.3 ms, p95 15.4 ms. In batches of 16: 103.2 images per second. CPU (ONNX Runtime CPUExecutionProvider); no GPU was used.

## Defects passed as good (PatchCore, test)

- images/test/plain-r20-005.png: broken yarn, score 0.892

## Not measured

Real fabric photographs, real cameras and lighting, line speed, missing or repeated video frames, GPU, and how people use the review queue. Nothing here is factory acceptance: a pilot needs its own good images per fabric, calibrated lighting and camera mounting, and operator review of every rejection.
