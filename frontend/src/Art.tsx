import { Ticket } from "lucide-react";
export function Brand() {
  return (
    <a className="wordmark" href="/">
      <Ticket size={30} strokeWidth={2.6} />
      Tonight
    </a>
  );
}
const range = (n: number) => Array.from({ length: n }, (_, i) => i);
export function Skyline() {
  return (
    <svg
      className="skyline"
      viewBox="0 0 1000 320"
      preserveAspectRatio="xMaxYMid slice"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="sky" x2="0" y2="1">
          <stop stopColor="#353091" />
          <stop offset=".43" stopColor="#db639e" />
          <stop offset=".74" stopColor="#ff9c57" />
          <stop offset="1" stopColor="#613493" />
        </linearGradient>
        <linearGradient id="sun" x2="0" y2="1">
          <stop stopColor="#fff9d5" />
          <stop offset="1" stopColor="#ffad50" />
        </linearGradient>
        <pattern
          id="windows"
          width="13"
          height="12"
          patternUnits="userSpaceOnUse"
        >
          <path d="M0 2h5M7 8h3" stroke="#ffc37e" strokeWidth="2" />
        </pattern>
      </defs>
      <rect width="1000" height="320" fill="url(#sky)" />
      {range(92).map((i) => (
        <circle
          key={i}
          cx={(i * 139) % 1000}
          cy={(i * i * 31) % 120}
          r={(i % 3) * 0.45 + 0.35}
          fill="white"
          opacity=".65"
        />
      ))}
      <circle cx="745" cy="157" r="95" fill="url(#sun)" />
      <path
        d="M480 134l177 -6 79 6M770 99l120 -7 110 7M700 161l300 -7v7"
        fill="#ffb599"
        opacity=".6"
      />
      {[0, 1].map((layer) => (
        <g key={layer} fill={layer ? "#342061" : "#803469"}>
          {range(46).map((i) => {
            const h =
              13 +
              (((i + 5 * layer) ** 2 * 19) % 65) +
              (i === 39 || i === 26 ? 64 : 0);
            const x = i * 23 + layer * 9,
              y = 225 - h + layer * 19;
            return (
              <g key={i}>
                <rect x={x} y={y} width="24" height={h} />
                <rect x={x + 4} y={y - 6} width="15" height="7" />
                {i % 3 === 0 && (
                  <path d={`M${x + 10} ${y}v-26`} stroke="currentColor" />
                )}
                {layer === 1 && (
                  <rect
                    x={x + 2}
                    y={y + 4}
                    width="18"
                    height={h - 5}
                    fill="url(#windows)"
                    opacity={i % 2 ? 0.6 : 0.2}
                  />
                )}
              </g>
            );
          })}
        </g>
      ))}
      <rect y="244" width="1000" height="76" fill="#493487" />
      {range(125).map((i) => (
        <path
          key={i}
          d={`M${((i * 117) % 560) + 440} ${246 + ((i * i) % 73)}h${6 + (i % 31)}`}
          stroke={i % 3 ? "#9663c4" : "#ffab80"}
          opacity=".68"
          strokeWidth="2"
        />
      ))}
      <g stroke="#191538" fill="none">
        <path
          d="M370 195Q510 202 610 80Q760 315 950 54L1020 147"
          strokeWidth="4"
        />
        {range(34).map((i) => (
          <path
            key={i}
            d={`M${610 + (300 * i) / 34 + 40 * (i / 34) ** 2} ${80 + (470 * i) / 34 - 496 * (i / 34) ** 2}V224`}
          />
        ))}
        <path d="M610 71V272M950 44V285M360 229H1000" strokeWidth="14" />
        <path d="M360 217H1000" strokeWidth="3" />
      </g>
      <path
        d="M350 320V214L600 256L680 320M817 320L1000 253V320"
        fill="#161332"
      />
    </svg>
  );
}
export function Poster({ category, url }: { category: string; url?: string }) {
  const type = category.toUpperCase();
  const cover = ["TALK", "CONCERT", "MOVIE", "WORKSHOP"].includes(type)
    ? "/covers/" + type.toLowerCase() + ".jpg"
    : undefined;
  const style =
    type === "MOVIE" ? 1 : type === "CONCERT" ? 2 : type === "WORKSHOP" ? 3 : 0;
  return (
    <span className={"event-art print" + style}>
      <svg
        viewBox="0 0 320 190"
        preserveAspectRatio="xMidYMid slice"
        aria-hidden="true"
      >
        {style === 0 ? (
          range(16).map((i) => (
            <rect
              key={i}
              x={72 + i * 4}
              y={-12 + i * 3}
              width={206 - i * 10}
              height={206 - i * 10}
              rx="16"
              transform={`rotate(${i * 4 + 14} 170 95)`}
              fill="none"
              stroke={i % 3 ? "#aaa2ff" : "#fff"}
              strokeWidth="2.5"
            />
          ))
        ) : style === 1 ? (
          <>
            <circle cx="160" cy="82" r="62" fill="#ffcc95" />
            {range(16).map((i) => (
              <path
                key={i}
                transform={`translate(${i < 8 ? 0 : 320} 0) scale(${i < 8 ? 1 : -1} 1)`}
                d={`M${(i % 8) * 20} 190V0L${(i % 8) * 20 + 15} ${(i % 8) * 18}V190`}
                fill="#271326"
              />
            ))}
            <path d="M161 141L84 190H236Z" fill="#ffac78" />
          </>
        ) : style === 2 ? (
          range(40).map((i) => (
            <ellipse
              key={i}
              cx={i * 10 - 40}
              cy={90 + 35 * Math.cos(i * 0.22)}
              rx="24"
              ry={48 + 18 * Math.sin(i * 0.4)}
              stroke="#ffc8df"
              strokeWidth="2"
              fill="none"
              transform={`rotate(32 ${i * 10 - 40} 90)`}
            />
          ))
        ) : (
          range(12).map((i) => (
            <path
              key={i}
              transform={`rotate(${30 * i} 160 95)`}
              d="M160 95Q170 0 240 -12Q220 90 160 95"
              fill={i % 2 ? "#164954" : "#fdf3c1"}
            />
          ))
        )}
      </svg>
      {(url || cover) && (
        <img
          src={url || cover}
          alt=""
          referrerPolicy="no-referrer"
          onError={({ currentTarget: img }) => {
            if (cover && img.getAttribute("src") !== cover) img.src = cover;
            else img.hidden = true;
          }}
        />
      )}
      <small>{category}</small>
    </span>
  );
}
