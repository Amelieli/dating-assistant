#!/usr/bin/env python3
"""
K-Means Clustering Analysis for Dating Profiles

Clusters profiles based on features like age, distance, profile completeness, etc.
Generates visualizations to help identify profile archetypes.
"""

import json
import numpy as np
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend
import matplotlib.pyplot as plt
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler
from sklearn.decomposition import PCA
from pathlib import Path
from collections import Counter
import warnings
warnings.filterwarnings('ignore')

# Set style for better looking plots
plt.style.use('dark_background')


def load_profiles_from_api():
    """Load profiles from the running API."""
    import requests
    try:
        # Get all profiles (mutual + incoming)
        mutual = requests.get('http://localhost:5001/matches/mutual', timeout=5).json()
        incoming = requests.get('http://localhost:5001/matches/incoming', timeout=5).json()
        
        profiles = mutual.get('matches', []) + incoming.get('likes', [])
        print(f"Loaded {len(profiles)} profiles from API")
        return profiles
    except Exception as e:
        print(f"Could not load from API: {e}")
        return None


def load_profiles_from_file():
    """Load profiles from JSON files."""
    data_dir = Path("data")
    profiles = []
    
    # Load Tinder data
    tinder_files = sorted(data_dir.glob("tinder_full_data_*.json"), reverse=True)
    if tinder_files:
        with open(tinder_files[0], 'r') as f:
            data = json.load(f)
        
        for like in data.get('likes_you', []):
            user = like.get('user', {})
            profiles.append(convert_tinder_user(user))
        
        for match in data.get('matches', []):
            person = match.get('person', {})
            profiles.append(convert_tinder_user(person, is_match=True))
    
    print(f"Loaded {len(profiles)} profiles from files")
    return profiles


def convert_tinder_user(user, is_match=False):
    """Convert raw Tinder user to profile dict."""
    # Extract age
    birth_date = user.get('birth_date', '')
    age = 30
    if birth_date:
        try:
            year = int(birth_date[:4])
            age = 2026 - year
        except:
            pass
    
    # Extract city
    city = user.get('city', {})
    city_name = city.get('name', '') if isinstance(city, dict) else ''
    
    # Extract job
    jobs = user.get('jobs', [])
    has_job = bool(jobs)
    
    # Extract school
    schools = user.get('schools', [])
    has_education = bool(schools)
    
    # Extract descriptors
    descriptors = user.get('selected_descriptors', [])
    height = None
    smokes = None
    drinks = None
    
    for d in descriptors:
        desc_id = d.get('id', '')
        if desc_id == 'de_30':
            meas = d.get('measurable_selection', {})
            height = meas.get('value')
        elif desc_id == 'de_11':  # Smoking
            choices = d.get('choice_selections', [])
            if choices:
                name = choices[0].get('name', '').lower()
                smokes = 'no' if 'non' in name or 'never' in name else 'yes'
        elif desc_id == 'de_22':  # Drinking
            choices = d.get('choice_selections', [])
            if choices:
                drinks = 'yes'
    
    # Check verification
    verified = False
    for badge in user.get('badges', []):
        if badge.get('type') in ['selfie_verified', 'photo_verified']:
            verified = True
    
    return {
        'name': user.get('name', 'Unknown'),
        'age': age,
        'city': city_name,
        'bio': user.get('bio', ''),
        'photo_count': len(user.get('photos', [])),
        'has_job': has_job,
        'has_education': has_education,
        'height_cm': height,
        'verified': verified,
        'smokes': smokes,
        'drinks': drinks,
        'is_match': is_match,
        'descriptor_count': len(descriptors),
    }


def extract_features(profiles):
    """Extract numerical features for clustering."""
    features = []
    valid_profiles = []
    
    for p in profiles:
        # Skip profiles with too little data
        if not p.get('age'):
            continue
        
        # Feature vector
        feature = [
            p.get('age', 30),
            p.get('photo_count', 0),
            len(p.get('bio', '') or ''),  # Bio length
            1 if p.get('verified') else 0,
            1 if p.get('has_job') else 0,
            1 if p.get('has_education') else 0,
            p.get('height_cm', 175) or 175,  # Default height
            p.get('descriptor_count', 0),
            1 if p.get('is_match') else 0,
            1 if p.get('smokes') == 'yes' else 0,
        ]
        
        features.append(feature)
        valid_profiles.append(p)
    
    return np.array(features), valid_profiles


def find_optimal_k(X_scaled, max_k=10):
    """Find optimal number of clusters using elbow method."""
    inertias = []
    K_range = range(2, max_k + 1)
    
    for k in K_range:
        kmeans = KMeans(n_clusters=k, random_state=42, n_init=10)
        kmeans.fit(X_scaled)
        inertias.append(kmeans.inertia_)
    
    return list(K_range), inertias


def describe_cluster(profiles, cluster_id):
    """Generate a description of a cluster."""
    if not profiles:
        return "Empty cluster"
    
    ages = [p['age'] for p in profiles]
    verified_pct = sum(1 for p in profiles if p.get('verified')) / len(profiles) * 100
    match_pct = sum(1 for p in profiles if p.get('is_match')) / len(profiles) * 100
    has_job_pct = sum(1 for p in profiles if p.get('has_job')) / len(profiles) * 100
    avg_photos = np.mean([p.get('photo_count', 0) for p in profiles])
    avg_bio_len = np.mean([len(p.get('bio', '') or '') for p in profiles])
    
    desc = f"Cluster {cluster_id}: {len(profiles)} profiles\n"
    desc += f"  Age: {np.mean(ages):.0f} (range {min(ages)}-{max(ages)})\n"
    desc += f"  Verified: {verified_pct:.0f}%\n"
    desc += f"  Mutual matches: {match_pct:.0f}%\n"
    desc += f"  Has job listed: {has_job_pct:.0f}%\n"
    desc += f"  Avg photos: {avg_photos:.1f}\n"
    desc += f"  Avg bio length: {avg_bio_len:.0f} chars\n"
    
    return desc


def run_clustering_analysis():
    """Main clustering analysis."""
    print("=" * 60)
    print(" DATING PROFILE CLUSTERING ANALYSIS")
    print("=" * 60)
    
    # Load profiles
    profiles = load_profiles_from_api()
    if not profiles:
        profiles = load_profiles_from_file()
    
    if not profiles:
        print("No profiles found!")
        return
    
    # Extract features
    print("\nExtracting features...")
    X, valid_profiles = extract_features(profiles)
    print(f"  {len(valid_profiles)} profiles with valid features")
    print(f"  {X.shape[1]} features per profile")
    
    # Scale features
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)
    
    # Find optimal K
    print("\nFinding optimal number of clusters...")
    K_range, inertias = find_optimal_k(X_scaled, max_k=8)
    
    # Use K=5 as a good default for dating profiles
    optimal_k = 5
    print(f"  Using K={optimal_k} clusters")
    
    # Run K-means
    kmeans = KMeans(n_clusters=optimal_k, random_state=42, n_init=10)
    clusters = kmeans.fit_predict(X_scaled)
    
    # Add cluster labels to profiles
    for i, p in enumerate(valid_profiles):
        p['cluster'] = int(clusters[i])
    
    # PCA for visualization
    pca = PCA(n_components=2)
    X_pca = pca.fit_transform(X_scaled)
    
    # Generate meaningful cluster names based on characteristics
    cluster_labels = []
    for i in range(optimal_k):
        cluster_profiles = [p for p in valid_profiles if p['cluster'] == i]
        if not cluster_profiles:
            cluster_labels.append(f"Cluster {i}")
            continue
        
        # Calculate stats
        avg_age = np.mean([p['age'] for p in cluster_profiles])
        verified_pct = sum(1 for p in cluster_profiles if p.get('verified')) / len(cluster_profiles)
        avg_bio = np.mean([len(p.get('bio', '') or '') for p in cluster_profiles])
        match_pct = sum(1 for p in cluster_profiles if p.get('is_match')) / len(cluster_profiles)
        
        # Assign label based on dominant characteristic
        if match_pct > 0.2:
            label = "Mutual Matches"
        elif verified_pct > 0.9 and avg_age > 42:
            label = "Mature & Verified"
        elif verified_pct > 0.9 and avg_age <= 37:
            label = "Young & Verified"
        elif verified_pct < 0.1:
            label = "Unverified Casual"
        elif avg_bio > 300:
            label = "Detailed Profiles"
        elif avg_bio > 150:
            label = "Moderate Effort"
        elif verified_pct > 0.8:
            label = "Verified Standard"
        else:
            label = "Mixed Group"
        
        cluster_labels.append(f"{label} (n={len(cluster_profiles)})")
    
    print(f"\nCluster Labels: {cluster_labels}")
    
    # Create visualizations
    print("\nGenerating visualizations...")
    fig = plt.figure(figsize=(18, 14))
    fig.suptitle('Dating Profile Clustering Analysis', fontsize=18, color='white', y=0.98)
    
    # 1. Elbow plot
    ax1 = fig.add_subplot(2, 3, 1)
    ax1.plot(K_range, inertias, 'o-', color='#8b5cf6', linewidth=2, markersize=8)
    ax1.axvline(x=optimal_k, color='#22c55e', linestyle='--', label=f'K={optimal_k}')
    ax1.set_xlabel('Number of Clusters (K)')
    ax1.set_ylabel('Inertia')
    ax1.set_title('Elbow Method')
    ax1.legend()
    ax1.grid(True, alpha=0.3)
    
    # 2. PCA scatter plot with clusters
    ax2 = fig.add_subplot(2, 3, 2)
    colors = ['#ef4444', '#22c55e', '#3b82f6', '#eab308', '#8b5cf6']
    for i in range(optimal_k):
        mask = clusters == i
        ax2.scatter(X_pca[mask, 0], X_pca[mask, 1], 
                   c=colors[i], label=cluster_labels[i], alpha=0.6, s=30)
    ax2.set_xlabel('PCA Component 1')
    ax2.set_ylabel('PCA Component 2')
    ax2.set_title('Profile Clusters (PCA)')
    ax2.legend(loc='upper left', fontsize=8)
    ax2.grid(True, alpha=0.3)
    
    # 3. Cluster sizes with labels
    ax3 = fig.add_subplot(2, 3, 3)
    cluster_counts = Counter(clusters)
    bars = ax3.bar(range(optimal_k), [cluster_counts[i] for i in range(optimal_k)], 
                   color=colors)
    ax3.set_xlabel('Cluster')
    ax3.set_ylabel('Number of Profiles')
    ax3.set_title('Cluster Sizes')
    ax3.set_xticks(range(optimal_k))
    # Use short labels for x-axis
    short_labels = [l.split(' (')[0][:12] for l in cluster_labels]
    ax3.set_xticklabels(short_labels, rotation=30, ha='right', fontsize=8)
    for bar, count in zip(bars, [cluster_counts[i] for i in range(optimal_k)]):
        ax3.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 5, 
                str(count), ha='center', color='white', fontsize=10)
    
    # 4. Age distribution by cluster
    ax4 = fig.add_subplot(2, 3, 4)
    age_data = [[p['age'] for p in valid_profiles if p['cluster'] == i] for i in range(optimal_k)]
    bp = ax4.boxplot(age_data, patch_artist=True)
    for patch, color in zip(bp['boxes'], colors):
        patch.set_facecolor(color)
        patch.set_alpha(0.7)
    ax4.set_xlabel('Cluster')
    ax4.set_ylabel('Age')
    ax4.set_title('Age Distribution by Cluster')
    
    # 5. Verification & Match rates by cluster
    ax5 = fig.add_subplot(2, 3, 5)
    x = np.arange(optimal_k)
    width = 0.35
    
    verified_rates = []
    match_rates = []
    for i in range(optimal_k):
        cluster_profiles = [p for p in valid_profiles if p['cluster'] == i]
        if cluster_profiles:
            verified_rates.append(sum(1 for p in cluster_profiles if p.get('verified')) / len(cluster_profiles) * 100)
            match_rates.append(sum(1 for p in cluster_profiles if p.get('is_match')) / len(cluster_profiles) * 100)
        else:
            verified_rates.append(0)
            match_rates.append(0)
    
    ax5.bar(x - width/2, verified_rates, width, label='Verified %', color='#22c55e', alpha=0.8)
    ax5.bar(x + width/2, match_rates, width, label='Match %', color='#8b5cf6', alpha=0.8)
    ax5.set_xlabel('Cluster')
    ax5.set_ylabel('Percentage')
    ax5.set_title('Verified & Match Rates by Cluster')
    ax5.set_xticks(x)
    ax5.legend()
    
    # 6. Feature importance (cluster centers heatmap)
    ax6 = fig.add_subplot(2, 3, 6)
    feature_names = ['Age', 'Photos', 'Bio Len', 'Verified', 'Has Job', 
                     'Education', 'Height', 'Descriptors', 'Is Match', 'Smokes']
    centers = kmeans.cluster_centers_
    im = ax6.imshow(centers.T, cmap='RdYlGn', aspect='auto')
    ax6.set_xticks(range(optimal_k))
    # Use short labels
    ax6.set_xticklabels([l.split(' (')[0][:10] for l in cluster_labels], rotation=45, ha='right', fontsize=8)
    ax6.set_yticks(range(len(feature_names)))
    ax6.set_yticklabels(feature_names, fontsize=9)
    ax6.set_title('Cluster Centers (Normalized)')
    plt.colorbar(im, ax=ax6, shrink=0.8)
    
    plt.tight_layout(rect=[0, 0.08, 1, 0.96], h_pad=3, w_pad=2)
    
    # Add legend box at bottom
    legend_text = "CLUSTER LEGEND:\n"
    for i, label in enumerate(cluster_labels):
        cluster_profiles = [p for p in valid_profiles if p['cluster'] == i]
        avg_age = np.mean([p['age'] for p in cluster_profiles]) if cluster_profiles else 0
        verified_pct = sum(1 for p in cluster_profiles if p.get('verified')) / len(cluster_profiles) * 100 if cluster_profiles else 0
        avg_bio = np.mean([len(p.get('bio', '') or '') for p in cluster_profiles]) if cluster_profiles else 0
        legend_text += f"  C{i}: {label.split(' (')[0]:20s} | Age: {avg_age:.0f} | Verified: {verified_pct:.0f}% | Avg Bio: {avg_bio:.0f} chars\n"
    
    fig.text(0.5, 0.02, legend_text, ha='center', va='bottom', fontsize=10, 
             color='white', family='monospace',
             bbox=dict(boxstyle='round', facecolor='#2a2a4a', edgecolor='#8b5cf6', alpha=0.9))
    
    # Save the figure
    output_path = Path('data/cluster_analysis.png')
    output_path.parent.mkdir(exist_ok=True)
    plt.savefig(output_path, dpi=120, bbox_inches='tight', facecolor='#1a1a2e', pad_inches=0.5)
    print(f"\nVisualization saved to: {output_path}")
    
    # Print cluster descriptions
    print("\n" + "=" * 60)
    print(" CLUSTER DESCRIPTIONS")
    print("=" * 60)
    
    cluster_names = []
    for i in range(optimal_k):
        cluster_profiles = [p for p in valid_profiles if p['cluster'] == i]
        desc = describe_cluster(cluster_profiles, i)
        print(f"\n{desc}")
        
        # Generate a name for the cluster based on characteristics
        if cluster_profiles:
            verified_pct = sum(1 for p in cluster_profiles if p.get('verified')) / len(cluster_profiles)
            match_pct = sum(1 for p in cluster_profiles if p.get('is_match')) / len(cluster_profiles)
            avg_age = np.mean([p['age'] for p in cluster_profiles])
            has_job_pct = sum(1 for p in cluster_profiles if p.get('has_job')) / len(cluster_profiles)
            
            if match_pct > 0.3:
                name = "High Interest"
            elif verified_pct > 0.7:
                name = "Verified & Serious"
            elif has_job_pct > 0.7:
                name = "Career-Focused"
            elif avg_age < 30:
                name = "Young & Casual"
            elif avg_age > 40:
                name = "Mature"
            else:
                name = "Average"
            
            cluster_names.append(name)
            print(f"  >> Archetype: {name}")
    
    # Save and close (don't show interactive - it blocks)
    plt.close()
    
    print(f"\nDone! View the visualization at: {output_path.absolute()}")
    
    return valid_profiles, clusters, kmeans


if __name__ == "__main__":
    run_clustering_analysis()
