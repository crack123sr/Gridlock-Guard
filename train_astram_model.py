"""
GridLock Guard - ML Model Training Script (FIXED)
Trains CatBoost regressor with ABSOLUTE demand scoring
Fixed: Proper NaN handling for categorical features
"""

import pandas as pd
import numpy as np
from catboost import CatBoostRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import r2_score, mean_absolute_error, mean_squared_error
import pickle
import warnings

warnings.filterwarnings('ignore')

print("="*70)
print("GridLock Guard - Improved Model Training (ABSOLUTE SCORING)")
print("="*70)

# ============================================================================
# STEP 1: LOAD AND EXPLORE DATA
# ============================================================================

print("\n[1] Loading Astram event data...")
df = pd.read_csv('Astram event data_anonymized - Astram event data_anonymizedb40ac87.csv')
print(f"✓ Loaded {len(df)} incidents")

# ============================================================================
# STEP 2: FEATURE ENGINEERING
# ============================================================================

print("\n[2] Engineering features from Astram data...")

df = df.copy()

# Parse dates
df['start_datetime'] = pd.to_datetime(df['start_datetime'], utc=True, errors='coerce')
df['closed_datetime'] = pd.to_datetime(df['closed_datetime'], utc=True, errors='coerce')

# Temporal features
df['hour'] = df['start_datetime'].dt.hour
df['day_of_week'] = df['start_datetime'].dt.dayofweek
df['month'] = df['start_datetime'].dt.month
df['is_peak_hour'] = df['hour'].isin([5,6,7,8,9,17,18,19,20,21,22]).astype(int)

# Duration in minutes
df['duration_minutes'] = (df['closed_datetime'] - df['start_datetime']).dt.total_seconds() / 60
df['duration_minutes'] = df['duration_minutes'].clip(lower=0)
df['duration_minutes'].fillna(df['duration_minutes'].median(), inplace=True)

# Event characteristics
df['requires_closure_flag'] = df['requires_road_closure'].astype(int)

# Priority encoding
priority_encode = {'High': 2, 'Low': 1}
df['priority_encoded'] = df['priority'].map(priority_encode).fillna(1)

# Event cause severity
cause_severity = {
    'accident': 5,
    'public_event': 4,
    'vip_movement': 4,
    'protest': 4,
    'procession': 4,
    'construction': 3,
    'congestion': 3,
    'water_logging': 3,
    'tree_fall': 2,
    'road_conditions': 2,
    'pot_holes': 2,
    'Debris': 2,
    'debris': 2,
    'Fog / Low Visibility': 2,
    'vehicle_breakdown': 1,
    'test_demo': 0,
    'others': 1
}

df['cause_severity'] = df['event_cause'].map(cause_severity).fillna(1)

# Hotspot density features
corridor_counts = df['corridor'].value_counts().to_dict()
zone_counts = df['zone'].value_counts().to_dict()
df['corridor_incident_density'] = df['corridor'].map(corridor_counts).fillna(1)
df['zone_incident_density'] = df['zone'].map(zone_counts).fillna(1)

# Location features (normalized 0-1)
df['latitude_normalized'] = (df['latitude'] - df['latitude'].min()) / (df['latitude'].max() - df['latitude'].min())
df['longitude_normalized'] = (df['longitude'] - df['longitude'].min()) / (df['longitude'].max() - df['longitude'].min())

# Status flag
df['is_active'] = (df['status'] == 'active').astype(int)

print("✓ Created all features")

# ============================================================================
# STEP 3: CREATE DEMAND SCORE (ABSOLUTE, NOT NORMALIZED)
# ============================================================================

print("\n[3] Creating demand score with ABSOLUTE SCORING...")

df['demand_score'] = (
    (df['priority_encoded'] * 15) +
    (df['cause_severity'] * 8) +
    (df['requires_closure_flag'] * 20) +
    (df['is_peak_hour'] * 10) +
    (np.log1p(df['corridor_incident_density']) * 2) +
    (np.log1p(df['duration_minutes'] / 60) * 3)
)

df['demand_score'] = np.clip(df['demand_score'], 0, 100)

print(f"✓ Demand score range: {df['demand_score'].min():.1f} - {df['demand_score'].max():.1f}")
print(f"✓ Mean demand: {df['demand_score'].mean():.1f}")
print(f"✓ Std dev: {df['demand_score'].std():.1f}")

# Show score distribution
print("\n📊 Demand Score Distribution:")
percentiles = [10, 25, 50, 75, 90]
for p in percentiles:
    val = df['demand_score'].quantile(p/100)
    print(f"  {p}th percentile: {val:.1f}")

print("\n📊 Score Ranges:")
ranges = [(0, 20, "🟢 Low Impact"), 
          (20, 40, "🟡 Medium-Low"),
          (40, 60, "🟠 Medium"),
          (60, 80, "🔴 High"),
          (80, 100, "🔴🔴 Critical")]

for min_s, max_s, label in ranges:
    count = len(df[(df['demand_score'] >= min_s) & (df['demand_score'] < max_s)])
    pct = count / len(df) * 100
    print(f"  {min_s:3d}-{max_s:3d}: {label:<20} ({count:5d} incidents, {pct:5.1f}%)")

# ============================================================================
# STEP 4: PREPARE FEATURES & TARGET
# ============================================================================

print("\n[4] Preparing features for model training...")

numeric_features = [
    'hour', 'day_of_week', 'month', 'is_peak_hour', 'duration_minutes',
    'priority_encoded', 'cause_severity', 'requires_closure_flag',
    'corridor_incident_density', 'zone_incident_density',
    'latitude_normalized', 'longitude_normalized', 'is_active'
]

categorical_features = [
    'event_type', 'event_cause', 'priority', 'status', 'zone'
]

# ============================================================================
# CRITICAL FIX: ROBUST NaN HANDLING
# ============================================================================

print("\n[✓] Cleaning data - ROBUST NaN HANDLING:")

# 1. Fill numeric NaN values FIRST
print("  • Filling numeric features...")
for col in numeric_features:
    nan_count = df[col].isna().sum()
    if nan_count > 0:
        print(f"    - {col}: {nan_count} NaN values")
        df[col].fillna(df[col].median(), inplace=True)

# 2. Convert categorical columns to STRING and fill NaN
print("  • Filling categorical features...")
for col in categorical_features:
    # Convert to string first
    df[col] = df[col].astype(str)
    
    # Check for NaN before conversion
    nan_count = (df[col] == 'nan') | (df[col] == 'None') | (df[col] == '')
    
    if nan_count.sum() > 0:
        print(f"    - {col}: {nan_count.sum()} NaN/None/empty values")
        # Replace NaN strings with 'Unknown'
        df[col] = df[col].replace(['nan', 'None', '', '<NA>'], 'Unknown')
    
    # Final fallback
    if df[col].isna().sum() > 0:
        print(f"    - {col}: Still has {df[col].isna().sum()} NaN - filling with 'Unknown'")
        df[col].fillna('Unknown', inplace=True)

# 3. Verify NO NaN values remain
print("\n  ✓ Verification:")
numeric_nan = df[numeric_features].isna().sum().sum()
categorical_nan = df[categorical_features].isna().sum().sum()
print(f"    - Numeric features NaN count: {numeric_nan}")
print(f"    - Categorical features NaN count: {categorical_nan}")

if numeric_nan > 0 or categorical_nan > 0:
    print("    ❌ WARNING: Still have NaN values!")
    print(f"       Numeric: {df[numeric_features].isna().sum()}")
    print(f"       Categorical: {df[categorical_features].isna().sum()}")
    print("    Attempting final cleanup...")
    
    # Final cleanup
    df[numeric_features] = df[numeric_features].fillna(df[numeric_features].median())
    df[categorical_features] = df[categorical_features].fillna('Unknown')
    
    print("    ✓ Final cleanup complete")
else:
    print("    ✓ All NaN values cleaned!")

# Create feature matrix
X = df[numeric_features + categorical_features].copy()
y = df['demand_score'].copy()

combined = pd.concat([X, y], axis=1)

before = len(combined)

combined = combined.dropna()

after = len(combined)

print(f"Removed {before-after} rows containing NaN")

X = combined.drop(columns=['demand_score'])
y = combined['demand_score']

# Verify data types
print("\n  ✓ Feature types:")
print(f"    - Numeric: {len(numeric_features)} columns")
print(f"    - Categorical (string): {len(categorical_features)} columns")

# Final validation before train/test split
print("\n  ✓ Data validation before split:")
print(f"    - Total samples: {len(X)}")
print(f"    - No NaN in X: {X.isna().sum().sum() == 0}")
print(f"    - No NaN in y: {y.isna().sum() == 0}")

if X.isna().sum().sum() > 0 or y.isna().sum() > 0:
    print("    ❌ ERROR: Data still has NaN values!")
    print(X.isna().sum())
    raise ValueError("Cannot proceed with NaN values in data")

print(f"✓ Features ready: {len(X.columns)} total ({len(numeric_features)} numeric + {len(categorical_features)} categorical)")

# ============================================================================
# STEP 5: TRAIN-TEST SPLIT
# ============================================================================

print("\n[5] Splitting data (80/20)...")

X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.2, random_state=42
)

# Verify split has no NaN
print(f"✓ Train: {len(X_train)} | Test: {len(X_test)}")
print(f"✓ X_train NaN: {X_train.isna().sum().sum()}")
print(f"✓ X_test NaN: {X_test.isna().sum().sum()}")

if X_train.isna().sum().sum() > 0 or X_test.isna().sum().sum() > 0:
    raise ValueError("Train/test split has NaN values!")

# ============================================================================
# STEP 6: TRAIN CATBOOST MODEL
# ============================================================================

print("\n[6] Training CatBoost regressor...")
print("   (This may take 1-2 minutes...)")

model = CatBoostRegressor(
    iterations=500,
    learning_rate=0.05,
    depth=6,
    l2_leaf_reg=5,
    cat_features=categorical_features,
    random_seed=42,
    verbose=100,
    early_stopping_rounds=50
)

try:
    model.fit(
        X_train, y_train,
        eval_set=(X_test, y_test),
        use_best_model=True,
        verbose=False
    )
    print("✓ Training complete!")
except Exception as e:
    print(f"❌ Training failed: {e}")
    print("\nDebugging info:")
    print(f"X_train dtypes:\n{X_train.dtypes}")
    print(f"\nX_train head:\n{X_train.head()}")
    raise

# ============================================================================
# STEP 7: EVALUATE MODEL
# ============================================================================

print("\n[7] Model Performance:")

y_train_pred = model.predict(X_train)
y_test_pred = model.predict(X_test)

train_r2 = r2_score(y_train, y_train_pred)
test_r2 = r2_score(y_test, y_test_pred)
train_mae = mean_absolute_error(y_train, y_train_pred)
test_mae = mean_absolute_error(y_test, y_test_pred)
train_rmse = np.sqrt(mean_squared_error(y_train, y_train_pred))
test_rmse = np.sqrt(mean_squared_error(y_test, y_test_pred))

print(f"\nTraining Set:")
print(f"  R² Score: {train_r2:.4f} ({train_r2*100:.2f}%)")
print(f"  MAE: {train_mae:.2f} points")
print(f"  RMSE: {train_rmse:.2f} points")

print(f"\nTest Set:")
print(f"  R² Score: {test_r2:.4f} ({test_r2*100:.2f}%)")
print(f"  MAE: {test_mae:.2f} points")
print(f"  RMSE: {test_rmse:.2f} points")

print(f"\n✅ Model explains {test_r2*100:.1f}% of demand variance")
print(f"✅ Average error: ±{test_mae:.1f} points on 0-100 scale")

# ============================================================================
# STEP 8: FEATURE IMPORTANCE
# ============================================================================

print("\n[8] Top 10 Most Important Features:")

feature_importance = pd.DataFrame({
    'feature': X.columns,
    'importance': model.get_feature_importance()
}).sort_values('importance', ascending=False)

for idx, row in feature_importance.head(10).iterrows():
    print(f"  {idx+1:2d}. {row['feature']:<30} {row['importance']:.4f}")

# ============================================================================
# STEP 9: SAVE MODEL
# ============================================================================

print("\n[9] Saving model...")

model.save_model('astram_demand_model.cbm')
with open('astram_demand_model.pkl', 'wb') as f:
    pickle.dump(model, f)
print("✓ Saved: astram_demand_model.pkl")

metadata = {
    'numeric_features': numeric_features,
    'categorical_features': categorical_features,
    'feature_names': X.columns.tolist(),
    'model_type': 'CatBoostRegressor (Absolute Scoring)',
    'training_date': pd.Timestamp.now().isoformat(),
    'training_samples': len(X_train),
    'test_r2_score': float(test_r2),
    'test_mae': float(test_mae),
    'target_variable': 'demand_score (0-100 absolute)',
    'target_range': (0, 100),
    'feature_importance': feature_importance.to_dict('list'),
    'score_description': 'Absolute 0-100 scoring. 0-20=Low, 20-40=Med-Low, 40-60=Medium, 60-80=High, 80-100=Critical'
}

with open('model_metadata.pkl', 'wb') as f:
    pickle.dump(metadata, f)
print("✓ Saved: model_metadata.pkl")

# ============================================================================
# FINAL SUMMARY
# ============================================================================

print("\n" + "="*70)
print("✅ MODEL TRAINING COMPLETE!")
print("="*70)

print("\n📁 Generated Files:")
print("  • astram_demand_model.pkl")
print("  • astram_demand_model.cbm")
print("  • model_metadata.pkl")

print(f"\n📊 Performance:")
print(f"  • Test R² Score: {test_r2*100:.2f}%")
print(f"  • Prediction Error: ±{test_mae:.1f} points")

print(f"\n🎯 What the Scores Mean:")
print(f"  🟢 0-20:   Low impact, minimal traffic disruption")
print(f"  🟡 20-40:  Medium-low impact, some delays")
print(f"  🟠 40-60:  Medium impact, noticeable congestion")
print(f"  🔴 60-80:  High impact, significant disruption")
print(f"  🔴🔴 80-100: Critical, major traffic chaos")

print(f"\n🚀 Next Steps:")
print(f"  1. Verify score distribution makes sense")
print(f"  2. Copy astram_demand_model.pkl to backend directory")
print(f"  3. Restart: python backend.py")
print(f"  4. Test by clicking incidents")

print("\n" + "="*70)