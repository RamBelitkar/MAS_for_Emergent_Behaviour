// Town colours: fixed order by town id, so a town keeps its colour when others join or leave.
export const SOCIETY_SLOT = 7;
export const townSlot = (towns: string[], id: string | null | undefined) => {
  const i = [...towns].sort().indexOf(id ?? "");
  return i < 0 ? 8 : (i % 6) + 1;
};
