// Vietnamese names of national teams. Matches name their teams in English (ESPN, StatsBomb), a Vietnamese question does
// not: "Nếu Pháp ghi bàn thì sao?". Names that are the same in both languages (Brazil, Argentina) need no line here.

/** English names as the sources write them, then the Vietnamese ones; the spaces of a name may also be hyphens. */
const COUNTRIES: [string, string][] = [
  ["Algeria", "An-giê-ri|Angiêri"],
  ["Australia", "Úc"],
  ["Austria", "Áo"],
  ["Belgium", "Bỉ"],
  ["Bulgaria", "Bungari|Bun-ga-ri"],
  ["Cambodia", "Campuchia|Cam-pu-chia"],
  ["Central African Republic", "Cộng hòa Trung Phi|Trung Phi"],
  ["Chile", "Chi-lê"],
  ["China|China PR", "Trung Quốc"],
  ["Czechia|Czech Republic", "Cộng hòa Séc|CH Séc|Séc"],
  ["Denmark", "Đan Mạch"],
  ["Dominican Republic", "Cộng hòa Dominica"],
  ["DR Congo|Congo DR", "Cộng hòa Dân chủ Congo|CHDC Congo"],
  ["Egypt", "Ai Cập"],
  ["England", "Anh"],
  ["Equatorial Guinea", "Guinea Xích Đạo"],
  ["Finland", "Phần Lan"],
  ["France", "Pháp"],
  ["Georgia", "Gruzia"],
  ["Germany", "Đức"],
  ["Greece", "Hy Lạp"],
  ["Hong Kong", "Hồng Kông|Hồng Công"],
  ["Hungary", "Hungari|Hung-ga-ri"],
  ["India", "Ấn Độ"],
  ["Indonesia", "Indo"],
  ["Ireland|Republic of Ireland", "Cộng hòa Ireland|Ai-len|Ailen"],
  ["Italy", "Ý|Italia"],
  ["Ivory Coast|Côte d'Ivoire", "Bờ Biển Ngà"],
  ["Japan", "Nhật Bản|Nhật"],
  ["Laos", "Lào"],
  ["Lebanon", "Li-băng|Liban"],
  ["Lithuania", "Litva"],
  ["Macau|Macao", "Ma Cao"],
  ["Malaysia", "Mã Lai"],
  ["Mongolia", "Mông Cổ"],
  ["Morocco", "Ma-rốc|Marốc|Maroc"],
  ["Myanmar", "Miến Điện"],
  ["Netherlands", "Hà Lan"],
  ["North Korea|Korea DPR", "Bắc Triều Tiên|Bắc Hàn|Triều Tiên"],
  ["North Macedonia", "Bắc Macedonia"],
  ["Northern Ireland", "Bắc Ireland|Bắc Ai-len|Bắc Ailen"],
  ["Norway", "Na Uy"],
  ["Philippines", "Phi-líp-pin|Philippin"],
  ["Poland", "Ba Lan"],
  ["Portugal", "Bồ Đào Nha"],
  ["Romania", "Rumani|Ru-ma-ni"],
  ["Russia", "Nga"],
  ["Saudi Arabia", "Ả Rập Xê Út|Ả Rập Saudi"],
  ["Singapore", "Singapo"],
  ["South Africa", "Nam Phi"],
  ["South Korea|Korea Republic", "Nam Triều Tiên|Hàn Quốc|Nam Hàn|Hàn"],
  ["South Sudan", "Nam Sudan"],
  ["Spain", "Tây Ban Nha"],
  ["Sweden", "Thụy Điển|Thuỵ Điển"],
  ["Switzerland", "Thụy Sĩ|Thuỵ Sĩ|Thụy Sỹ|Thuỵ Sỹ"],
  ["Taiwan|Chinese Taipei", "Đài Bắc Trung Hoa|Đài Loan"],
  ["Thailand", "Thái Lan|Thái"],
  ["Timor-Leste", "Đông Timor"],
  ["Türkiye|Turkey", "Thổ Nhĩ Kỳ|Thổ Nhĩ Kì"],
  ["Ukraine", "Ukraina|U-crai-na"],
  ["United Arab Emirates", "Các tiểu vương quốc Ả Rập thống nhất|UAE"],
  ["United States|USA", "Hoa Kỳ|Mỹ"],
  ["Vietnam", "Việt Nam"],
  ["Wales", "Xứ Wales"],
];
// Words that are also a name: "anh" (you, he), "áo" (shirt), "ý" (idea) count only with a capital ...
const ONLY_IN_CAPITALS = ["anh", "áo", "ý"];
// ... and these are no team at all, also at the start of a question
const NO_TEAM =
  "anh ấy|anh ta|anh em|anh ơi|anh cho|anh giúp|anh nghĩ|ý anh|ý em|ý tôi|ý mình|ý là|áo đấu|Nam Mỹ|Bắc Mỹ|Trung Mỹ|Mỹ La-tinh|Mỹ Latinh" +
  "|cập nhật|chủ nhật|sinh nhật|trạng thái|giải pháp|phương pháp|chiến pháp|biện pháp";

const keyOf = (name: string) => name.toLowerCase().replace(/hoà/g, "hòa").replace(/[\s-]+/g, " ");

const COUNTRY_OF = new Map(COUNTRIES.flatMap(([english, vi]) => vi.split("|").map((name) => [keyOf(name), english.split("|").map(keyOf)] as const)));

// all of them in one pattern, the longest first: "Bắc Triều Tiên" is not "Triều Tiên"
const ANY_NAME = new RegExp(
  String.raw`(^|[^\p{L}\p{N}_])(` +
    [...COUNTRY_OF.keys(), ...NO_TEAM.split("|").map(keyOf)]
      .sort((a, b) => b.length - a.length)
      .map((name) => name.replace("hòa", "(?:hòa|hoà)").replace(/ /g, String.raw`[\s-]+`))
      .join("|") +
    String.raw`)(?![\p{L}\p{N}_])`,
  "giu"
);

/** `question` with the Vietnamese name of a team in this match replaced by the name the match uses. */
export function withMatchNames(question: string, teams: string[]): string {
  return question.replace(ANY_NAME, (all: string, before: string, name: string) => {
    const key = keyOf(name);
    if (ONLY_IN_CAPITALS.includes(key) && name[0] === name[0].toLowerCase()) return all;
    const country = COUNTRY_OF.get(key);
    // "France Women's" is France too
    const team = teams.find((t) => country?.includes(keyOf(t).replace(/ women(?:'s)?$/, "")));
    return team ? before + team : all;
  });
}
