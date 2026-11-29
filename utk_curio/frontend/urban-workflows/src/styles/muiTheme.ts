import { createTheme } from "@mui/material/styles";

/**
 * The app's Material UI theme, around every page (index.tsx). Material UI's
 * parts take the page's font, where its own default theme names Roboto, which
 * Curio does not ship: the Data Pool's and the Simple View's tables, the Data
 * Summary's and a dataset's preview are Material UI's. A widget's controls
 * nest their own theme, widgetTheme, which inherits the font too.
 */
export const curioMuiTheme = createTheme({
  typography: { fontFamily: "inherit" },
});
