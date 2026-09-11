import type { Config } from "tailwindcss";
const themed=(name:string)=>`rgb(var(--${name}) / <alpha-value>)`;
export default {content:["./app/**/*.{ts,tsx}","./components/**/*.{ts,tsx}"],theme:{extend:{colors:{ink:"#111827",brand:"#16a34a",violet:{50:themed("violet-50"),100:themed("violet-100"),200:themed("violet-200"),300:themed("violet-300"),400:themed("violet-400"),500:themed("violet-500"),600:themed("violet-600")},zinc:{300:themed("zinc-300"),400:themed("zinc-400"),500:themed("zinc-500")}}}},plugins:[]} satisfies Config;
