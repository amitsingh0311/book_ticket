function stamp(date: Date) {
  return date
    .toISOString()
    .replace(/[-:]/g, "")
    .replace(/\.\d+Z$/, "Z");
}
function escapeText(value: string) {
  return value
    .replace(/\\/g, "\\\\")
    .replace(/\r\n?|\n/g, "\\n")
    .replace(/[,;]/g, "\\$&");
}
function fold(line: string) {
  let size = 0,
    result = "";
  const encoder = new TextEncoder();
  for (const c of line) {
    const bytes = encoder.encode(c).length;
    if (size + bytes > 75) {
      result += "\r\n ";
      size = 1;
    }
    result += c;
    size += bytes;
  }
  return result;
}
export function calendar(
  id: string,
  title: string,
  venue: string,
  start: string,
  end: string,
) {
  return [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Tonight//Show reminder//EN",
    "BEGIN:VEVENT",
    "UID:" + escapeText(id) + "@tonight",
    "DTSTAMP:" + stamp(new Date()),
    "DTSTART:" + stamp(new Date(start)),
    "DTEND:" + stamp(new Date(end)),
    "SUMMARY:" + escapeText(title),
    "LOCATION:" + escapeText(venue),
    "BEGIN:VALARM",
    "ACTION:DISPLAY",
    "DESCRIPTION:Show starts in one hour",
    "TRIGGER:-PT1H",
    "END:VALARM",
    "END:VEVENT",
    "END:VCALENDAR",
    "",
  ]
    .map(fold)
    .join("\r\n");
}
