import { timingSafeEqual } from 'node:crypto';

function safeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const first = Buffer.from(a, 'utf8');
  const second = Buffer.from(b, 'utf8');
  return first.length === second.length && timingSafeEqual(first, second);
}

export async function processDemoFall({body, pin, config, reserve, send, now = () => Date.now()}) {
  const { token, chatId, demoPin } = config;
  if (!token || !chatId || !demoPin || demoPin.length < 12) {
    return { status: 503, body: { ok: false, error: 'Telegram demo chưa được cấu hình ở Netlify.' } };
  }
  if (!safeEqual(pin, demoPin)) {
    return { status: 401, body: { ok: false, error: 'Mã kích hoạt Telegram không đúng.' } };
  }
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    return { status: 400, body: { ok: false, error: 'Dữ liệu không hợp lệ.' } };
  }
  const { prediction, timestamp, source, device_id: deviceId } = body;
  if (prediction !== 1 || source !== 'mock' || deviceId !== 'ROOM-01') {
    return { status: 400, body: { ok: false, error: 'Chỉ hỗ trợ sự kiện Ngã từ MOCK ROOM-01.' } };
  }
  if (typeof timestamp !== 'string' || timestamp.length > 50) {
    return { status: 400, body: { ok: false, error: 'Thiếu thời gian sự kiện.' } };
  }
  const at = Date.parse(timestamp);
  if (!Number.isFinite(at) || Math.abs(now() - at) > 120_000) {
    return { status: 400, body: { ok: false, error: 'Thời gian sự kiện không hợp lệ hoặc quá cũ.' } };
  }

  // Atomic key for each 60-second UTC window; shared across Netlify function instances.
  // Demo cooldown, not a production-grade transactional or rolling-window rate limiter.
  const slot = Math.floor(now() / 60_000);
  let claimed;
  try {
    claimed = await reserve(`room-01/${slot}`);
  } catch (_) {
    return { status: 503, body: { ok: false, error: 'Không kiểm tra được giới hạn gửi, chưa gửi Telegram.' } };
  }
  if (!claimed) {
    return { status: 200, body: { ok: true, sent: false, reason: 'cooldown', message: 'Đã bỏ qua cảnh báo trùng trong khoảng thời gian demo.' } };
  }

  const localTime = new Date(at).toLocaleString('vi-VN', {timeZone:'Asia/Ho_Chi_Minh', hour12:false});
  const message = [
    '🚨 CẢNH BÁO TÉ NGÃ — MÔ PHỎNG',
    'Thiết bị: ROOM-01 · Phòng giám sát 01',
    `Thời gian: ${localTime} (VN)`,
    'Trạng thái: NGÃ (1)',
    'Nguồn: LOCAL MOCK (Web/Android)',
    '⚠️ DỮ LIỆU GIẢ — KHÔNG PHẢI AI THẬT, KHÔNG DÙNG LÀM HỆ THỐNG AN TOÀN.'
  ].join('\n');
  try {
    await send({token, chatId, message});
    return { status: 200, body: { ok: true, sent: true, message: 'Đã gửi cảnh báo Telegram mô phỏng.' } };
  } catch (_) {
    // The time-slot reservation remains claimed to avoid duplicate sends on retry.
    return { status: 502, body: { ok: false, error: 'Telegram không xác nhận gửi thành công; xem Function logs.' } };
  }
}
