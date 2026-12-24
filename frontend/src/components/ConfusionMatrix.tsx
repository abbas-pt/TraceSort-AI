import React from 'react';

/**
 * ConfusionMatrix — D14 (Reza): Confusion matrix visualization component.
 * Renders a simple 2-class confusion matrix for pick/perception evaluation.
 */
interface ConfusionMatrixProps {
  truePositive: number;
  falsePositive: number;
  falseNegative: number;
  trueNegative: number;
}

export default function ConfusionMatrix({
  truePositive,
  falsePositive,
  falseNegative,
  trueNegative,
}: ConfusionMatrixProps): React.ReactElement {
  const total = truePositive + falsePositive + falseNegative + trueNegative;
  const accuracy = total > 0 ? ((truePositive + trueNegative) / total) * 100 : 0;

  return (
    <div style={{ padding: 16, fontFamily: 'system-ui, sans-serif' }}>
      <h2>Confusion Matrix</h2>
      <table style={{ borderCollapse: 'collapse', marginTop: 8 }}>
        <thead>
          <tr>
            <th style={{ border: '1px solid #999', padding: 8 }}></th>
            <th style={{ border: '1px solid #999', padding: 8 }}>Predicted Positive</th>
            <th style={{ border: '1px solid #999', padding: 8 }}>Predicted Negative</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td style={{ border: '1px solid #999', padding: 8, fontWeight: 'bold' }}>
              Actual Positive
            </td>
            <td style={{ border: '1px solid #999', padding: 8 }}>{truePositive}</td>
            <td style={{ border: '1px solid #999', padding: 8 }}>{falseNegative}</td>
          </tr>
          <tr>
            <td style={{ border: '1px solid #999', padding: 8, fontWeight: 'bold' }}>
              Actual Negative
            </td>
            <td style={{ border: '1px solid #999', padding: 8 }}>{falsePositive}</td>
            <td style={{ border: '1px solid #999', padding: 8 }}>{trueNegative}</td>
          </tr>
        </tbody>
      </table>
      <div style={{ marginTop: 12, fontSize: 14 }}>
        Accuracy: {accuracy.toFixed(1)}% ({total} samples)
      </div>
    </div>
  );
}
