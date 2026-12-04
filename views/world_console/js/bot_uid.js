// 与 kernel/channels/vocechat_dm.py 的 _MAX_UID 一致。
const MAX_BOT_UID = 9223372036854775807n;

export const BOT_UID_HELP = "请在 VoceChat 管理界面查看角色 Bot 的用户 ID。玩家 UID 请填入目标 ID。此处可留空，连通测试和握手消息必填。";
export const BOT_UID_ERROR = `Bot UID 必须是 1 至 ${MAX_BOT_UID} 之间的正整数，也可留空。`;

/** 小 UID 沿用数字，大 UID 用十进制文本跨过 JSON Bridge，避免舍入。 */
export function parseBotUid(value) {
  const text = value?.trim() ?? "";
  if (!text) return null;
  const digits = text.replace(/^0+/, "");
  if (!/^[0-9]{1,19}$/.test(digits) || BigInt(digits) > MAX_BOT_UID) {
    throw new Error(BOT_UID_ERROR);
  }
  const uid = Number(digits);
  return Number.isSafeInteger(uid) ? uid : digits;
}
