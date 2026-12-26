// The filmed side: found by the engine on the rider, unless chosen by hand.
export const SIDE_CHOICES = ["auto", "left", "right"] as const;
export type SideChoice = (typeof SIDE_CHOICES)[number];
