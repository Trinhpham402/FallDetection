"""V20 model architecture from the user-supplied v20 Colab notebook."""
import torch
import torch.nn as nn
class MultiScaleStem1D(nn.Module):
    def __init__(self, in_ch, out_ch):
        super().__init__()
        c1 = out_ch // 3
        c2 = out_ch // 3
        c3 = out_ch - c1 - c2
        self.b1 = nn.Conv1d(in_ch, c1, kernel_size=3,  stride=2, padding=1, bias=False)
        self.b2 = nn.Conv1d(in_ch, c2, kernel_size=7,  stride=2, padding=3, bias=False)
        self.b3 = nn.Conv1d(in_ch, c3, kernel_size=15, stride=2, padding=7, bias=False)
        self.bn = nn.BatchNorm1d(out_ch)
        self.act = nn.GELU()

    def forward(self, x):
        return self.act(self.bn(torch.cat([self.b1(x), self.b2(x), self.b3(x)], dim=1)))


class SEBlock1D(nn.Module):
    def __init__(self, channels, reduction=4):
        super().__init__()
        mid = max(8, channels // reduction)
        self.fc = nn.Sequential(
            nn.AdaptiveAvgPool1d(1),
            nn.Flatten(1),
            nn.Linear(channels, mid),
            nn.ReLU(inplace=True),
            nn.Linear(mid, channels),
            nn.Sigmoid(),
        )

    def forward(self, x):
        return x * self.fc(x).unsqueeze(-1)


class SEResidualCNNBlock(nn.Module):
    def __init__(self, in_ch, out_ch, kernel_size=5, dropout_rate=0.34):
        super().__init__()
        pad = (kernel_size - 1) // 2
        self.conv_block = nn.Sequential(
            nn.Conv1d(in_ch, out_ch, kernel_size=kernel_size, padding=pad, bias=False),
            nn.BatchNorm1d(out_ch),
            nn.GELU(),
            nn.Dropout(p=dropout_rate * 0.5),
            nn.Conv1d(out_ch, out_ch, kernel_size=kernel_size, padding=pad, bias=False),
            nn.BatchNorm1d(out_ch),
        )
        self.se = SEBlock1D(out_ch)
        self.shortcut = (
            nn.Sequential(nn.Conv1d(in_ch, out_ch, kernel_size=1, bias=False), nn.BatchNorm1d(out_ch))
            if in_ch != out_ch else nn.Identity()
        )
        self.act  = nn.GELU()
        self.pool = nn.AvgPool1d(kernel_size=2, stride=2)

    def forward(self, x):
        h = self.se(self.conv_block(x))
        return self.pool(self.act(h + self.shortcut(x)))


class DualBranch_GatedSE_CNN_BiLSTM_v20(nn.Module):
    """
    Kiến trúc Hai nhánh Cân bằng v20:
    - Nhánh 1 (Chuỗi 56x850): MultiScaleStem -> 3x SE-ResCNN -> BiLSTM -> Compact Attention/Segment Projection (192 chiều)
    - Nhánh 2 (Vật lý 32)   : LayerNorm -> MLP 2 tầng -> 96 chiều
    - Gated Cross-Modal Fusion: Cổng học thích nghi điều tiết nhánh vật lý trước khi hợp nhất (288 -> 192 -> 2 Heads)
    """
    def __init__(
        self,
        seq_channels=56,
        glob_features=32,
        num_cnn_layers=3,
        kernel_sizes=(11, 5, 7),
        base_filters=64,
        lstm_hidden=128,
        fuse_dim=192,
        glob_dim=96,
        dropout_rate=0.34,
        num_classes=5,
    ):
        super().__init__()
        self.stem = MultiScaleStem1D(seq_channels, base_filters)
        cnn_layers = []
        c_in = base_filters
        ch_sched = [base_filters, int(base_filters * 1.5), base_filters * 2, base_filters * 2]
        for i in range(num_cnn_layers):
            k_i = kernel_sizes[i] if isinstance(kernel_sizes, (list, tuple)) else int(kernel_sizes)
            c_out = ch_sched[min(i, len(ch_sched) - 1)]
            cnn_layers.append(SEResidualCNNBlock(c_in, c_out, kernel_size=k_i, dropout_rate=dropout_rate))
            c_in = c_out
        self.cnn = nn.Sequential(*cnn_layers)

        self.bilstm = nn.LSTM(
            input_size=c_in,
            hidden_size=lstm_hidden,
            num_layers=1,
            batch_first=True,
            bidirectional=True,
        )
        lstm_out_dim = lstm_hidden * 2
        self.attn = nn.Sequential(
            nn.Linear(lstm_out_dim, lstm_out_dim // 2),
            nn.Tanh(),
            nn.Linear(lstm_out_dim // 2, 1),
        )
        seg_ch = max(32, lstm_hidden // 2)
        self.seg_bottleneck = nn.Sequential(
            nn.Conv1d(lstm_out_dim, seg_ch, kernel_size=1, bias=False),
            nn.BatchNorm1d(seg_ch),
            nn.GELU(),
            nn.AdaptiveAvgPool1d(4),
        )
        temp_raw_dim = lstm_out_dim * 3 + seg_ch * 4
        self.temp_proj = nn.Sequential(
            nn.LayerNorm(temp_raw_dim),
            nn.Dropout(p=dropout_rate),
            nn.Linear(temp_raw_dim, fuse_dim),
            nn.LayerNorm(fuse_dim),
            nn.GELU(),
        )

        self.glob_mlp = nn.Sequential(
            nn.LayerNorm(glob_features),
            nn.Linear(glob_features, 128),
            nn.GELU(),
            nn.Dropout(p=dropout_rate * 0.6),
            nn.Linear(128, glob_dim),
            nn.LayerNorm(glob_dim),
            nn.GELU(),
        )

        # Gated Cross-Modal Fusion (cân bằng đóng góp nhánh vật lý với nhánh chuỗi!)
        self.fusion_gate = nn.Sequential(
            nn.Linear(fuse_dim + glob_dim, glob_dim),
            nn.Sigmoid(),
        )

        fused_total = fuse_dim + glob_dim
        self.fc_shared = nn.Sequential(
            nn.LayerNorm(fused_total),
            nn.Dropout(p=dropout_rate),
            nn.Linear(fused_total, fuse_dim),
            nn.GELU(),
            nn.Dropout(p=dropout_rate * 0.5),
        )
        self.head_5cls = nn.Linear(fuse_dim, num_classes)
        self.head_bin  = nn.Linear(fuse_dim, 2)

    def forward(self, x_seq, x_glob):
        h = self.cnn(self.stem(x_seq))
        lstm_out, _ = self.bilstm(h.transpose(1, 2))
        gap_mean = torch.mean(lstm_out, dim=1)
        gap_max  = torch.amax(lstm_out, dim=1)
        attn_w   = torch.softmax(self.attn(lstm_out), dim=1)
        gap_attn = torch.sum(lstm_out * attn_w, dim=1)
        seg_feat = self.seg_bottleneck(lstm_out.transpose(1, 2)).flatten(start_dim=1)

        h_temp = self.temp_proj(torch.cat([gap_mean, gap_max, gap_attn, seg_feat], dim=1))
        h_glob = self.glob_mlp(x_glob)

        g_w = self.fusion_gate(torch.cat([h_temp, h_glob], dim=1))
        h_fused = torch.cat([h_temp, h_glob * (0.5 + g_w)], dim=1)

        feat = self.fc_shared(h_fused)
        return self.head_5cls(feat), self.head_bin(feat)


def tinh_xac_suat_nga(l5, l2, prob_alpha=0.58):
    p5_fa = torch.softmax(l5, dim=1)[:, 0]
    p2_fa = torch.softmax(l2, dim=1)[:, 1]
    return prob_alpha * p5_fa + (1.0 - prob_alpha) * p2_fa


