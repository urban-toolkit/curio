"""Train View Field: learn what can be seen from anywhere in an area.

Input: views of the area, points with a bearing, a pitch and a column
share_<class> for each class of what is seen there, from 0 to 1.
Output: the field, which Estimate Views and Find Views read, with the views
held out, how far off a share is there, class by class, and the classes.
The Widgets tab sets how often it goes over the views, and the seed.
The network of the neural view field (IEEE TVCG, 2026).
"""
from view_field.training import train_view_field

return train_view_field(input_0, passes=int([!! passes !!]), seed=int([!! seed !!]))
