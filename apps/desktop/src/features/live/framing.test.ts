import { FramingVote } from "./framing";

describe("FramingVote", () => {
  it("shows an issue only when it persists", () => {
    const vote = new FramingVote(5, 0.6);
    expect(vote.push(["rider_too_small"])).toEqual(["rider_too_small"]);
    expect(vote.push([])).toEqual([]); // 1 of 2 frames: not a majority
    vote.push(["rider_too_small"]);
    expect(vote.push(["rider_too_small", "joints_hidden"])).toEqual(["rider_too_small"]);
  });

  it("forgets frames outside the window and keeps a stable order", () => {
    const vote = new FramingVote(3, 0.6);
    vote.push(["no_rider"]);
    vote.push(["joints_hidden", "camera_not_side_on"]);
    vote.push(["joints_hidden", "camera_not_side_on"]);
    expect(vote.push(["joints_hidden", "camera_not_side_on"])).toEqual([
      "camera_not_side_on",
      "joints_hidden",
    ]);
  });
});
