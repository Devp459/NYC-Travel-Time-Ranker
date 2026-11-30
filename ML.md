# ML report: predicting NYC trip-time ranges by mode

Team 404: Dhru Patel, Dev Patel, Vaibhav Bharati. CS 483, Big Data Mining.

## 1. Research question and methodology

### Research question

For a weekday trip between two NYC taxi zones between 4 and 7 PM, which mode is fastest (Citi Bike, yellow taxi, or Uber/Lyft), and how much does the travel time vary?

We answer it in two steps. First we predict a time range for each mode and zone pair. Then we rank the modes by their predicted median and say how sure we are.

### Method

We train quantile gradient-boosted trees (LightGBM). Each mode gets three models, one for the 10th, 50th and 90th percentile of trip minutes, so nine models in total. The p50 model gives the typical time and the p10 to p90 band gives the usual range. A single mean prediction would hide exactly the thing commuters care about, which is how bad a slow day can get.

The target is log(1 + minutes). Trip times are right-skewed, and quantiles pass through a monotone transform unchanged, so we fit on the log scale and convert back with expm1. The three quantile predictions for a trip are sorted before use, so p10 never lands above p90.

We compare against a baseline from notebook 04: for each mode and zone pair with at least 20 past trips, the historical median, p10 and p90. Pairs with too few trips fall back to the borough pair.

### Features

The model only sees things the app knows before a trip starts:

- pickup and dropoff zone and borough (categorical)
- hour (4, 5 or 6 PM) and day of week
- zone centroids (x and y in feet) and the straight-line distance between them in miles
- a flag for pickup and dropoff in the same zone
- traffic volume at the pickup and dropoff zone for that hour, using the borough average where a zone has no counter

We left out trip distance and fare on purpose. Both are strong predictors of duration, but neither is known when someone asks "how long will this take?", so using them would give a model the app could never run. We kept the feature list short and checked it with gain importance (below). Straight-line distance carries most of the signal for every mode, and the zone IDs come second.

![Feature importance of the p50 models](figures/06_feature_importance.png)

### Why this approach fits

- Zone pairs are sparse. Most of the 263 x 263 pairs have few trips for some mode, and the baseline falls back to coarse borough medians there. Boosted trees share information across pairs through distance, location and traffic.
- The relationships are not linear. Time grows with distance but depends on the borough pair and the hour.
- Quantile loss gives the range directly, with no assumption that errors are normal. They are clearly skewed.
- The data is large (about 338 million trips across the sources), so the preparation has to run on Spark.

## 2. Implementation and evaluation

### Data

Every trip is mapped to a start and end taxi zone and stored in one table, `trips_zoned`, with the same columns for all three modes. Rows loaded: 15.5M Citi Bike, 4.8M yellow taxi, 5.6M Uber/Lyft. We model weekdays from 4 to 7 PM only. Notebooks 00 to 05 build the data; notebook 06 trains the models.

### Split

The split is by time. Models train on the months before October and are tested on October, so no test trip is in training. Early stopping uses the latest training month as a validation set, and the final models are refit on all training months with the best iteration count. A mode with more than 1.5 million training trips is sampled down to about that many.

### Metrics

- MAE of the p50 prediction, in minutes
- coverage: the share of real trips between predicted p10 and p90 (the target is 80%)
- width of the p10 to p90 range, in minutes
- calibration for each quantile, the share of real trips at or below it

Notebook 08 adds pinball loss, a bootstrap confidence interval for the gain over the baseline, and a walk-forward test on April, July and October. In that notebook the 95% interval for the gain stays above zero for all three modes.

### PySpark pipeline

Notebook 06 runs the modeling on Spark:

1. The training trips are a Spark DataFrame filtered to weekday 4 to 7 PM before October. Per-mode row counts and sampling (`sampleBy`) run on the cluster.
2. Each trip row is repeated once per quantile with `explode`, then `groupBy("mode", "q").applyInPandas(...)` fits one LightGBM model per group. That gives 9 groups, so 9 Spark tasks, and the models are trained in parallel on the executors. Each task builds the features, runs early stopping, refits, and returns its model as text.
3. The driver collects only the 9 fitted models and writes them to a Databricks volume.
4. The October trips are scored with `mapInPandas(...)`. Each task reads the saved models and predicts p10, p50 and p90 for its partition. The scored trips go to the table `gbm_test_predictions` and the metrics to `gbm_metrics`.

One limit is that each individual LightGBM model is trained by one task on one executor, because LightGBM's own distributed mode is not available on Databricks Free Edition. The parallelism is across the nine models and across the data preparation and scoring, not inside a single model.

## 3. Parallel and distributed execution

All of this ran on Databricks Free Edition against Delta tables in `workspace.cs483`. The data loading, cleaning, zone matching, sampling, training and scoring are Spark jobs. The charts are drawn on the driver from the collected results.

### Spark execution DAGs

On Free Edition compute the Spark UI is not available, so the DAGs below are query profile screenshots.

![DAG of the training job: groupBy mode and quantile, applyInPandas](figures/dag_training.png)

![DAG of the scoring job: mapInPandas over the October trips](figures/dag_scoring.png)

### Team contributions

- Dev Patel: Taxi and Uber/Lyft data, quantile GBM (notebook 06), ranking logic (notebook 07)
- Dhru Patel: Citi Bike data, median baseline (notebook 04), Streamlit app
- Vaibhav Bharati: traffic counts and zone mapping (notebooks 02 and 03), evaluation (notebook 08), city map and charts

Every change went through a pull request.

## 4. Results

### Accuracy against the baseline

October test trips: 978,821 Citi Bike, 41,063 yellow taxi, 46,286 Uber/Lyft.

| Mode | MAE baseline (min) | MAE GBM (min) | Coverage baseline | Coverage GBM |
| --- | --- | --- | --- | --- |
| Citi Bike | 3.89 | 3.63 | 0.81 | 0.82 |
| Yellow taxi | 5.55 | 4.62 | 0.74 | 0.76 |
| Uber/Lyft | 7.35 | 5.17 | 0.74 | 0.75 |

The model beats the baseline on error for every mode. The gap is largest for Uber/Lyft, where trips are the most spread out and many zone pairs have thin history. Citi Bike was already well served by the baseline because it has by far the most trips.

![GBM against the baseline](figures/06_gbm_vs_baseline.png)

![Predicted median against actual trip time](figures/06_pred_vs_actual.png)

### Are the ranges honest?

Citi Bike coverage is close to the 80% target. Taxi and Uber/Lyft are a little under, at 76% and 75%. The calibration chart shows why: for the 90th percentile model, about 90% of Citi Bike trips fall at or below the prediction, but only about 83% (taxi) and 85% (Uber/Lyft) do. Their upper quantiles run slightly low, so the ranges are a bit too narrow. The typical p10 to p90 range is 9.8 minutes wide for Citi Bike, 11.0 for taxi and 12.3 for Uber/Lyft.

![Calibration](figures/06_calibration.png)

![Width of the predicted range](figures/06_interval_width.png)

![Error by hour](figures/06_error_by_hour.png)

### Ranking the modes

Notebook 07 turns the three ranges into an answer. It orders the modes by predicted median (rounded to a minute, ties broken by the narrower range), drops a mode when the trip is longer than the 99th percentile distance seen in training for that mode, and labels the result clear, likely, toss-up or only option by comparing ranges.

On October trips, the top pick was the truly fastest mode on 81% of trips. When the ranking was marked "likely" it was right 99% of the time (196 trips). Following the top pick cost about 0.5 minutes per trip on average, against 3.0 minutes for always taking a taxi and 4.5 for always taking Uber/Lyft. Always taking Citi Bike, where it is available, was close at 0.5.

![Ranking check on October](figures/07_ranking_check.png)

Across every zone pair, hour and weekday, Citi Bike ranks fastest on 16% of pairs, taxi on 42% and Uber/Lyft on 42%. Bike is the top pick on most short trips and on few of those over four miles. About 95% of rankings are toss-ups, because the ranges overlap. That is the main finding: for most trips the honest answer is a range per mode, not a winner.

![Fastest mode by trip length](figures/07_fastest_mode_share.png)

![Three example rankings](figures/07_example_trips.png)

### Conclusions

- Quantile GBMs predict trip-time ranges better than a historical median for all three modes, and the improvement is biggest where history is thinnest.
- Distance and location explain most of the variation. Traffic and hour barely show up among the top features.
- The ranges are slightly too narrow for taxi and Uber/Lyft. Recalibrating the p10 and p90 models is the first thing to fix.
- Taxi and Uber/Lyft come from an API sample (about 1 to 5% of trips) and Citi Bike covers 4 of 12 months. More data would help the car modes most.
- Trip times start at pickup, so waiting for a car or walking to a bike dock is not counted for.
