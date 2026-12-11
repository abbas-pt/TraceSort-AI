# D13 Google Colab Training Notebook (`simulation/notebooks/d13_yolo11_obb_colab.ipynb`)

This directory contains the Google Colab Jupyter notebook template for training `yolo11n-obb.pt` on Google Colab using a free T4 GPU.

## Notebook Structure (`d13_yolo11_obb_colab.ipynb`)
1. **Environment Setup & GPU Check**: Mount Google Drive (`/content/drive`), verify PyTorch CUDA availability and free T4 GPU tier.
2. **Dataset Preparation**: Unzip the TACO v3.4 OBB dataset archive (`taco_v34_obb.zip`) into `/content/datasets/taco_v34/obb/`.
3. **Ultralytics Installation**: Install `ultralytics` and dependencies.
4. **Model Training**: Train `yolo11n-obb.pt` for 50-100 epochs with `imgsz=640`, saving checkpoints to Google Drive every 5 epochs.
5. **Evaluation & Export**: Evaluate `best.pt` on the validation split, export metrics JSON (`mAP@50`, `mAP@50-95`, per-class AP), and copy production weights back to Google Drive (`/content/drive/MyDrive/TraceSort-Data/models/yolo11n_obb_v34/best.pt`).
