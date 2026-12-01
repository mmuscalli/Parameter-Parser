# Accuracy evaluation, November 2026: results

## E1 (written)

| Arm | Papers (with rows) | Cost | Hand recall, papers with rows (close) | Hand recall, all hand papers | Archive recall (pack's own quantities) | MS recall (pack's own quantities) | MS precision | Cells right | Figure rows waiting |
|---|---|---|---|---|---|---|---|---|---|
| A Standard, built-in pack | 32 (32) | $4.55 | – (–) | – | 0.756 (0.756) | 0.844 (0.869) | 0.834 | 0.958 | 1 |
| B Economy x3, built-in pack | 32 (32) | $0.73 | – (–) | – | 0.679 (0.68) | 0.799 (0.825) | 0.766 | 0.962 | 1 |
| C Standard, drafted pack | 32 (32) | $3.87 | – (–) | – | 0.527 (0.685) | 0.37 (0.785) | 0.917 | 0.909 | 0 |
| D Economy x3, drafted pack | 32 (32) | $0.67 | – (–) | – | 0.514 (0.667) | 0.363 (0.746) | 0.879 | 0.935 | 0 |
| L qwen3.8:27b (local), built-in pack | 4 (4) | $0.0 | – (–) | – | 0.543 (0.561) | 0.814 (0.872) | 0.749 | 0.953 | 0 |

### E1 (written): the same fact under any column

| Arm | MS recall by column family | MS recall, any column | MS precision by column family | MS precision, any column | supported by the MS or the paper |
|---|---|---|---|---|---|
| A | 0.844 | 0.907 | 0.834 | 0.906 | 0.925 |
| B | 0.799 | 0.853 | 0.766 | 0.879 | 0.9 |
| C | 0.37 | 0.02 | 0.917 | 0.092 | 0.874 |
| D | 0.363 | 0.017 | 0.879 | 0.093 | 0.807 |
| L | 0.814 | 0.903 | 0.749 | 0.877 | 0.91 |

## P1 (written)

| Arm | Papers (with rows) | Cost | Hand recall, papers with rows (close) | Hand recall, all hand papers | Archive recall (pack's own quantities) | MS recall (pack's own quantities) | MS precision | Cells right | Figure rows waiting |
|---|---|---|---|---|---|---|---|---|---|
| A Standard, built-in pack | 60 (59) | $6.09 | 0.717 (0.732) | 0.717 | – (–) | 0.884 (0.884) | 0.911 | 0.958 | 0 |
| B Economy x3, built-in pack | 60 (59) | $0.97 | 0.752 (0.758) | 0.752 | – (–) | 0.908 (0.908) | 0.849 | 0.897 | 0 |
| C Standard, drafted pack | 60 (60) | $6.41 | 0.716 (0.725) | 0.716 | – (–) | 0.713 (0.872) | 0.808 | 0.921 | 0 |
| D Economy x3, drafted pack | 60 (59) | $0.99 | 0.702 (0.73) | 0.702 | – (–) | 0.687 (0.828) | 0.738 | 0.911 | 0 |
| F Standard, built-in pack, plots read automatically | 60 (59) | $10.68 | 0.736 (0.753) | 0.736 | – (–) | 0.884 (0.884) | 0.827 | 0.913 | 131 |
| L qwen3.8:27b (local), built-in pack | 12 (12) | $0.0 | 0.799 (0.799) | 0.799 | – (–) | 0.772 (0.783) | 0.829 | 0.781 | 0 |

### P1 (written): the same fact under any column

| Arm | MS recall by column family | MS recall, any column | MS precision by column family | MS precision, any column | supported by the MS or the paper |
|---|---|---|---|---|---|
| A | 0.884 | 0.842 | 0.911 | 0.856 | 0.927 |
| B | 0.908 | 0.842 | 0.849 | 0.784 | 0.873 |
| C | 0.713 | 0.756 | 0.808 | 0.792 | 0.89 |
| D | 0.687 | 0.718 | 0.738 | 0.745 | 0.862 |
| F | 0.884 | 0.842 | 0.827 | 0.792 | 0.86 |
| L | 0.772 | 0.669 | 0.829 | 0.727 | 0.833 |

## P2 (written)

| Arm | Papers (with rows) | Cost | Hand recall, papers with rows (close) | Hand recall, all hand papers | Archive recall (pack's own quantities) | MS recall (pack's own quantities) | MS precision | Cells right | Figure rows waiting |
|---|---|---|---|---|---|---|---|---|---|
| A Standard, built-in pack | 16 (15) | $2.29 | – (–) | – | – (–) | 0.727 (0.745) | 0.804 | 0.907 | 0 |
| B Economy x3, built-in pack | 16 (16) | $0.57 | – (–) | – | – (–) | 0.807 (0.809) | 0.754 | 0.843 | 0 |
| C Standard, drafted pack | 16 (15) | $2.64 | – (–) | – | – (–) | 0.35 (0.537) | 0.599 | 0.806 | 0 |
| D Economy x3, drafted pack | 16 (15) | $0.62 | – (–) | – | – (–) | 0.346 (0.594) | 0.516 | 0.741 | 0 |

### P2 (written): the same fact under any column

| Arm | MS recall by column family | MS recall, any column | MS precision by column family | MS precision, any column | supported by the MS or the paper |
|---|---|---|---|---|---|
| A | 0.727 | 0.701 | 0.804 | 0.681 | 0.86 |
| B | 0.807 | 0.736 | 0.754 | 0.604 | 0.82 |
| C | 0.35 | 0.427 | 0.599 | 0.516 | 0.782 |
| D | 0.346 | 0.431 | 0.516 | 0.473 | 0.8 |

## P3 (written)

| Arm | Papers (with rows) | Cost | Hand recall, papers with rows (close) | Hand recall, all hand papers | Archive recall (pack's own quantities) | MS recall (pack's own quantities) | MS precision | Cells right | Figure rows waiting |
|---|---|---|---|---|---|---|---|---|---|
| A Standard, built-in pack | 10 (6) | $0.85 | – (–) | – | – (–) | 0.476 (0.505) | 0.59 | 0.612 | 0 |
| B Economy x3, built-in pack | 10 (9) | $0.11 | – (–) | – | – (–) | 0.569 (0.627) | 0.362 | 0.605 | 0 |
| C Standard, drafted pack | 10 (8) | $1.12 | – (–) | – | – (–) | 0.22 (0.595) | 0.278 | 0.827 | 0 |
| D Economy x3, drafted pack | 10 (7) | $0.15 | – (–) | – | – (–) | 0.218 (0.618) | 0.255 | 0.828 | 0 |

### P3 (written): the same fact under any column

| Arm | MS recall by column family | MS recall, any column | MS precision by column family | MS precision, any column | supported by the MS or the paper |
|---|---|---|---|---|---|
| A | 0.476 | 0.433 | 0.59 | 0.483 | 0.74 |
| B | 0.569 | 0.552 | 0.362 | 0.387 | 0.735 |
| C | 0.22 | 0.415 | 0.278 | 0.312 | 0.656 |
| D | 0.218 | 0.292 | 0.255 | 0.245 | 0.69 |

## E1 (reviewed)

| Arm | Papers (with rows) | Cost | Hand recall, papers with rows (close) | Hand recall, all hand papers | Archive recall (pack's own quantities) | MS recall (pack's own quantities) | MS precision | Cells right | Figure rows waiting |
|---|---|---|---|---|---|---|---|---|---|
| A Standard, built-in pack | 32 (32) | $4.55 | – (–) | – | 0.756 (0.757) | 0.844 (0.869) | 0.832 | 0.958 | 1 |
| B Economy x3, built-in pack | 32 (32) | $0.73 | – (–) | – | 0.679 (0.68) | 0.799 (0.825) | 0.766 | 0.962 | 1 |
| C Standard, drafted pack | 32 (32) | $3.87 | – (–) | – | 0.527 (0.685) | 0.37 (0.786) | 0.914 | 0.905 | 0 |
| D Economy x3, drafted pack | 32 (32) | $0.67 | – (–) | – | 0.514 (0.667) | 0.363 (0.746) | 0.879 | 0.935 | 0 |
| L qwen3.8:27b (local), built-in pack | 4 (4) | $0.0 | – (–) | – | 0.543 (0.561) | 0.814 (0.872) | 0.745 | 0.953 | 0 |

### E1 (reviewed): the same fact under any column

| Arm | MS recall by column family | MS recall, any column | MS precision by column family | MS precision, any column | supported by the MS or the paper |
|---|---|---|---|---|---|
| A | 0.844 | 0.89 | 0.832 | 0.862 | 0.879 |
| B | 0.799 | 0.836 | 0.766 | 0.858 | 0.879 |
| C | 0.37 | 0.026 | 0.914 | 0.096 | 0.679 |
| D | 0.363 | 0.019 | 0.879 | 0.105 | 0.778 |
| L | 0.814 | 0.886 | 0.745 | 0.814 | 0.845 |

## P1 (reviewed)

| Arm | Papers (with rows) | Cost | Hand recall, papers with rows (close) | Hand recall, all hand papers | Archive recall (pack's own quantities) | MS recall (pack's own quantities) | MS precision | Cells right | Figure rows waiting |
|---|---|---|---|---|---|---|---|---|---|
| A Standard, built-in pack | 60 (59) | $6.09 | 0.724 (0.739) | 0.724 | – (–) | 0.844 (0.899) | 0.857 | 0.955 | 0 |
| B Economy x3, built-in pack | 60 (59) | $0.97 | 0.759 (0.764) | 0.759 | – (–) | 0.841 (0.914) | 0.801 | 0.898 | 0 |
| C Standard, drafted pack | 60 (60) | $6.41 | 0.734 (0.742) | 0.734 | – (–) | 0.726 (0.915) | 0.775 | 0.922 | 0 |
| D Economy x3, drafted pack | 60 (59) | $0.99 | 0.718 (0.744) | 0.718 | – (–) | 0.701 (0.867) | 0.72 | 0.913 | 0 |
| F Standard, built-in pack, plots read automatically | 60 (59) | $10.68 | 0.743 (0.76) | 0.743 | – (–) | 0.844 (0.899) | 0.808 | 0.906 | 115 |
| L qwen3.8:27b (local), built-in pack | 12 (12) | $0.0 | 0.805 (0.805) | 0.805 | – (–) | 0.7 (0.781) | 0.778 | 0.783 | 0 |

### P1 (reviewed): the same fact under any column

| Arm | MS recall by column family | MS recall, any column | MS precision by column family | MS precision, any column | supported by the MS or the paper |
|---|---|---|---|---|---|
| A | 0.844 | 0.806 | 0.857 | 0.818 | 0.875 |
| B | 0.841 | 0.779 | 0.801 | 0.752 | 0.825 |
| C | 0.726 | 0.738 | 0.775 | 0.762 | 0.838 |
| D | 0.701 | 0.709 | 0.72 | 0.733 | 0.822 |
| F | 0.844 | 0.806 | 0.808 | 0.775 | 0.829 |
| L | 0.7 | 0.643 | 0.778 | 0.705 | 0.79 |

## P2 (reviewed)

| Arm | Papers (with rows) | Cost | Hand recall, papers with rows (close) | Hand recall, all hand papers | Archive recall (pack's own quantities) | MS recall (pack's own quantities) | MS precision | Cells right | Figure rows waiting |
|---|---|---|---|---|---|---|---|---|---|
| A Standard, built-in pack | 16 (15) | $2.29 | – (–) | – | – (–) | 0.699 (0.746) | 0.78 | 0.888 | 0 |
| B Economy x3, built-in pack | 16 (16) | $0.57 | – (–) | – | – (–) | 0.787 (0.818) | 0.757 | 0.857 | 0 |
| C Standard, drafted pack | 16 (15) | $2.64 | – (–) | – | – (–) | 0.403 (0.595) | 0.595 | 0.791 | 0 |
| D Economy x3, drafted pack | 16 (15) | $0.62 | – (–) | – | – (–) | 0.402 (0.636) | 0.547 | 0.69 | 0 |

### P2 (reviewed): the same fact under any column

| Arm | MS recall by column family | MS recall, any column | MS precision by column family | MS precision, any column | supported by the MS or the paper |
|---|---|---|---|---|---|
| A | 0.699 | 0.693 | 0.78 | 0.699 | 0.814 |
| B | 0.787 | 0.709 | 0.757 | 0.647 | 0.8 |
| C | 0.403 | 0.534 | 0.595 | 0.594 | 0.742 |
| D | 0.402 | 0.475 | 0.547 | 0.511 | 0.724 |

## P3 (reviewed)

| Arm | Papers (with rows) | Cost | Hand recall, papers with rows (close) | Hand recall, all hand papers | Archive recall (pack's own quantities) | MS recall (pack's own quantities) | MS precision | Cells right | Figure rows waiting |
|---|---|---|---|---|---|---|---|---|---|
| A Standard, built-in pack | 10 (6) | $0.85 | – (–) | – | – (–) | 0.41 (0.505) | 0.416 | 0.611 | 0 |
| B Economy x3, built-in pack | 10 (9) | $0.11 | – (–) | – | – (–) | 0.47 (0.636) | 0.287 | 0.61 | 0 |
| C Standard, drafted pack | 10 (8) | $1.12 | – (–) | – | – (–) | 0.285 (0.595) | 0.291 | 0.544 | 0 |
| D Economy x3, drafted pack | 10 (7) | $0.15 | – (–) | – | – (–) | 0.229 (0.618) | 0.213 | 0.859 | 0 |

### P3 (reviewed): the same fact under any column

| Arm | MS recall by column family | MS recall, any column | MS precision by column family | MS precision, any column | supported by the MS or the paper |
|---|---|---|---|---|---|
| A | 0.41 | 0.484 | 0.416 | 0.506 | 0.598 |
| B | 0.47 | 0.467 | 0.287 | 0.372 | 0.567 |
| C | 0.285 | 0.465 | 0.291 | 0.343 | 0.509 |
| D | 0.229 | 0.374 | 0.213 | 0.334 | 0.523 |
