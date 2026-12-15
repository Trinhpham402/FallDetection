"""Model architecture and score copied from Kiên v13 notebook."""
import torch
import torch.nn as nn

class ResidualCNNBlock(nn.Module):
    def __init__(self, in_ch, out_ch, kernel_size=5, dropout_rate=0.20):
        super().__init__()
        pad = (kernel_size - 1) // 2
        self.conv_block = nn.Sequential(
            nn.Conv1d(in_ch, out_ch, kernel_size=kernel_size, padding=pad, bias=False),
            nn.BatchNorm1d(out_ch),
            nn.ReLU(inplace=True),
            nn.Dropout(p=dropout_rate * 0.5),
            nn.Conv1d(out_ch, out_ch, kernel_size=kernel_size, padding=pad, bias=False),
            nn.BatchNorm1d(out_ch)
        )
        self.shortcut = (
            nn.Sequential(
                nn.Conv1d(in_ch, out_ch, kernel_size=1, bias=False),
                nn.BatchNorm1d(out_ch)
            )
            if in_ch != out_ch else nn.Identity()
        )
        self.act = nn.ReLU(inplace=True)
        self.pool = nn.AvgPool1d(kernel_size=2, stride=2)

    def forward(self, x):
        return self.pool(self.act(self.conv_block(x) + self.shortcut(x)))


class Upgraded_My_CNN_BiLSTM(nn.Module):
    def __init__(
        self,
        in_channels=141,
        num_cnn_layers=3,
        kernel_sizes=(11, 5, 7),
        base_filters=64,
        lstm_hidden=128,
        dropout_rate=0.20,
        num_classes=5
    ):
        super().__init__()
        self.stem = nn.Sequential(
            nn.Conv1d(in_channels, base_filters, kernel_size=7, stride=2, padding=3, bias=False),
            nn.BatchNorm1d(base_filters),
            nn.ReLU(inplace=True)
        )
        cnn_layers = []
        c_in = base_filters
        channel_schedule = [base_filters, int(base_filters * 1.5), base_filters * 2, base_filters * 2]
        for i in range(num_cnn_layers):
            k_i = kernel_sizes[i] if isinstance(kernel_sizes, (list, tuple)) else int(kernel_sizes)
            c_out = channel_schedule[min(i, len(channel_schedule) - 1)]
            cnn_layers.append(ResidualCNNBlock(c_in, c_out, kernel_size=k_i, dropout_rate=dropout_rate))
            c_in = c_out

        self.cnn = nn.Sequential(*cnn_layers)
        self.lstm_input_size = c_in

        self.bilstm = nn.LSTM(
            input_size=self.lstm_input_size,
            hidden_size=lstm_hidden,
            num_layers=1,
            batch_first=True,
            bidirectional=True
        )
        lstm_out_dim = lstm_hidden * 2
        self.seg_pool = nn.AdaptiveAvgPool1d(4)
        total_feat_dim = lstm_out_dim * 2 + (lstm_out_dim * 4)

        self.fc_shared = nn.Sequential(
            nn.LayerNorm(total_feat_dim),
            nn.Dropout(p=dropout_rate),
            nn.Linear(total_feat_dim, lstm_out_dim),
            nn.ReLU(inplace=True),
            nn.Dropout(p=dropout_rate * 0.5)
        )
        self.head_5cls = nn.Linear(lstm_out_dim, num_classes)
        self.head_bin  = nn.Linear(lstm_out_dim, 2)

    def forward(self, x):
        h = self.stem(x)
        h = self.cnn(h)
        seq = h.transpose(1, 2)
        lstm_out, _ = self.bilstm(seq)

        gap_mean = torch.mean(lstm_out, dim=1)
        gap_max  = torch.amax(lstm_out, dim=1)
        seg_feat = self.seg_pool(lstm_out.transpose(1, 2)).flatten(start_dim=1)

        feat = self.fc_shared(torch.cat([gap_mean, gap_max, seg_feat], dim=1))
        return self.head_5cls(feat), self.head_bin(feat)

def tinh_xac_suat_nga(l5, l2):
    p5_fa = torch.softmax(l5, dim=1)[:, 0]
    p2_fa = torch.softmax(l2, dim=1)[:, 1]
    return 0.55 * p5_fa + 0.45 * p2_fa


def load_ensemble(path):
    # Chi cho phep cac kieu NumPy can thiet voi checkpoint do Kien cung cap.
    # Giu weights_only=True, khong tat co che bao ve cua PyTorch.
    import numpy as np
    from numpy._core.multiarray import _reconstruct
    allowed = [
        _reconstruct, np.ndarray, np.dtype,
        np.dtypes.Float64DType, np.dtypes.Float32DType, np.dtypes.Int64DType,
    ]
    with torch.serialization.safe_globals(allowed):
        ckpt = torch.load(path, map_location='cpu', weights_only=True)
    cfg=ckpt['config']
    models=[]
    for key in ('model_seed42','model_seed102'):
        m=Upgraded_My_CNN_BiLSTM(in_channels=141, **{k:cfg[k] for k in ('num_cnn_layers','kernel_sizes','base_filters','lstm_hidden','dropout_rate')})
        m.load_state_dict(ckpt[key],strict=True)
        m.eval()
        models.append(m)
    return models
