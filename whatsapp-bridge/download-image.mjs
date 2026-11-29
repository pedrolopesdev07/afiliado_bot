import {lookup} from "node:dns/promises";
import {get} from "node:https";
import {isIP} from "node:net";
import ipaddr from "ipaddr.js";

// Resolve once per hop. Feed that exact address to TLS while preserving the original host for SNI.
export async function downloadImage(source) {
  let url = new URL(source);
  const signal = AbortSignal.timeout(12000);
  for (let hop = 0; hop <= 3; hop++) {
    if (url.protocol !== "https:" || url.username || url.password || (url.port && url.port !== "443")) {
      throw new Error("Invalid image origin");
    }
    const host = url.hostname.replace(/^\[|\]$/g, "");
    const records = isIP(host) ? [{address: host, family: isIP(host)}] : await lookup(host, {all: true});
    if (!records.length || records.some(({address}) => ipaddr.process(address).range() !== "unicast")) {
      throw new Error("Image address is not public");
    }
    const record = records[0];
    const response = await new Promise((resolve, reject) => {
      get(url, {agent: false, signal, family: record.family,
        lookup: (_, options, cb) => options.all ? cb(null, [record]) : cb(null, record.address, record.family),
      }, resolve).on("error", reject);
    });
    try {
      if ([301, 302, 303, 307, 308].includes(response.statusCode) && response.headers.location) {
        url = new URL(response.headers.location, url);
        continue;
      }
      if (response.statusCode !== 200 || !/^image\/(jpeg|png|webp)(;|$)/i.test(response.headers["content-type"] || "")) {
        throw new Error("Invalid image response");
      }
      const chunks = [];
      let size = 0;
      for await (const chunk of response) {
        size += chunk.length;
        if (size > 5 * 1024 * 1024) throw new Error("Image too large");
        chunks.push(chunk);
      }
      return Buffer.concat(chunks);
    } finally {
      response.destroy();
    }
  }
  throw new Error("Too many image redirects");
}
