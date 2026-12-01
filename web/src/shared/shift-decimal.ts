/** Shift a number's decimal point without introducing binary rounding artifacts. */
export function shiftDecimal(value: number, places: number): number {
  const [coefficient, exponent = "0"] = String(value).split("e");
  return Number(`${coefficient}e${Number(exponent) + places}`);
}
