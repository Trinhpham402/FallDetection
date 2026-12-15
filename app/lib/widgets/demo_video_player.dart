import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';

/// Video được đóng gói sẵn trong app, KHÔNG phải camera thật hay video sự kiện.
class DemoVideoPlayer extends StatefulWidget {
  const DemoVideoPlayer({super.key});

  @override
  State<DemoVideoPlayer> createState() => _DemoVideoPlayerState();
}

class _DemoVideoPlayerState extends State<DemoVideoPlayer> {
  late final VideoPlayerController _controller;
  bool _ready = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _controller = VideoPlayerController.asset('assets/video/room_demo.mp4');
    _controller.addListener(_refreshPlayback);
    _initialize();
  }

  Future<void> _initialize() async {
    try {
      await _controller.initialize();
      await _controller.setLooping(true);
      if (!mounted) return;
      setState(() => _ready = true);
    } catch (error) {
      if (!mounted) return;
      setState(() => _error = 'Không mở được video minh họa: $error');
    }
  }

  void _refreshPlayback() {
    if (mounted && _ready) setState(() {});
  }

  @override
  void dispose() {
    _controller.removeListener(_refreshPlayback);
    _controller.dispose();
    super.dispose();
  }

  String _formatDuration(Duration duration) {
    String two(int n) => n.toString().padLeft(2, '0');
    return '${two(duration.inMinutes)}:${two(duration.inSeconds.remainder(60))}';
  }

  @override
  Widget build(BuildContext context) {
    final position = _ready ? _controller.value.position : Duration.zero;
    final duration = _ready ? _controller.value.duration : Duration.zero;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Row(children: [
              Icon(Icons.movie_outlined, color: Colors.deepOrange),
              SizedBox(width: 8),
              Expanded(child: Text('VIDEO MÔ PHỎNG · KHÔNG PHẢI CAMERA THẬT',
                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 12))),
            ]),
            const SizedBox(height: 10),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.all(16),
                child: Text(_error!, style: const TextStyle(color: Colors.red)),
              )
            else if (!_ready)
              const AspectRatio(
                aspectRatio: 16 / 9,
                child: Center(child: CircularProgressIndicator()),
              )
            else
              AspectRatio(
                aspectRatio: _controller.value.aspectRatio,
                child: VideoPlayer(_controller),
              ),
            if (_ready) ...[
              const SizedBox(height: 6),
              VideoProgressIndicator(_controller,
                  allowScrubbing: true,
                  colors: VideoProgressColors(
                    playedColor: Theme.of(context).colorScheme.primary,
                    bufferedColor: Colors.black26,
                    backgroundColor: Colors.black12,
                  )),
              Row(children: [
                IconButton(
                  tooltip: _controller.value.isPlaying ? 'Tạm dừng' : 'Phát video',
                  onPressed: () {
                    if (_controller.value.isPlaying) {
                      _controller.pause();
                    } else {
                      _controller.play();
                    }
                  },
                  icon: Icon(_controller.value.isPlaying
                      ? Icons.pause_circle_filled : Icons.play_circle_fill),
                ),
                IconButton(
                  tooltip: 'Phát lại từ đầu',
                  onPressed: () async {
                    await _controller.seekTo(Duration.zero);
                    await _controller.play();
                  },
                  icon: const Icon(Icons.replay),
                ),
                const Spacer(),
                Text('${_formatDuration(position)} / ${_formatDuration(duration)}',
                    style: const TextStyle(fontSize: 12)),
              ]),
            ],
            const Text(
              'Hoạt cảnh giả lập chung cho demo. KHÔNG ghi hình người thật, '
              'KHÔNG liên kết với thời điểm dự đoán trong lịch sử.',
              style: TextStyle(fontSize: 12, color: Colors.deepOrange),
            ),
          ],
        ),
      ),
    );
  }
}
