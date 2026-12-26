import { describe, expect, it } from "vitest";
import { displayName } from "./displayName";

describe("displayName", () => {
  it.each([
    ["ZOMATO BLR IN", "Zomato"],
    ["DMART AVENUE SUPERMARTS", "Dmart Avenue Supermarts"],
    ["UBER SYSTEMS", "Uber Systems"],
    ["SRI LAKSHMI TIFFIN ROOMS IN", "Sri Lakshmi Tiffin Rooms"],
    ["LIC OF INDIA", "LIC of India"],
    ["SWIGGY", "Swiggy"],
    ["HDFC BANK ATM", "HDFC Bank ATM"],
    ["BUNDL TECHNOLOGIES PVT LTD", "Bundl Technologies PVT LTD"],
    ["UPI MUM IN", "UPI"],
    ["  ZOMATO  BLR  IN  ", "Zomato"],
    ["NETFLIX.COM", "Netflix.com"],
    ["BOOKING.CO.IN", "Booking.co.in"],
    ["AMAZON.IN BLR IN", "Amazon.in"],
    ["WIKIPEDIA.ORG", "Wikipedia.org"],
    ["NOTION.IO", "Notion.io"],
    ["SUPPORT.NET", "Support.net"],
  ])("turns %j into %j", (raw, expected) => {
    expect(displayName(raw)).toBe(expected);
  });

  it("returns mixed-case input unchanged apart from trimming", () => {
    expect(displayName("Cult.fit")).toBe("Cult.fit");
    expect(displayName("  Swiggy Instamart ")).toBe("Swiggy Instamart");
  });

  it("returns text without letters unchanged", () => {
    expect(displayName("1234")).toBe("1234");
    expect(displayName("")).toBe("");
  });

  it("keeps a lone name that ends in a location code pair", () => {
    expect(displayName("BLR IN")).toBe("BLR");
  });
});
