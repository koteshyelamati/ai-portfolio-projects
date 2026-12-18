// CloudFront Function (cloudfront-js-2.0), viewer request, default (S3) behaviour only.
// Sends Angular deep links such as /board/42 to /index.html so the router can handle them.
// A distribution-wide 403/404 -> index.html error page would also rewrite the API's JSON
// 404s, which is why this runs as a function scoped to the SPA behaviour instead.
function handler(event) {
  var request = event.request;
  var uri = request.uri;
  var lastSegment = uri.substring(uri.lastIndexOf('/') + 1);
  // Files (main-AB12CD34.js, favicon.ico) have an extension; routes do not.
  if (lastSegment.indexOf('.') === -1) {
    request.uri = '/index.html';
  }
  return request;
}
