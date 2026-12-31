import numpy as np
import pandas as pd

temperature = input_0.read(1, masked=True).astype(float).filled(np.nan)
return pd.DataFrame({"mean": [float(np.nanmean(temperature))]})
