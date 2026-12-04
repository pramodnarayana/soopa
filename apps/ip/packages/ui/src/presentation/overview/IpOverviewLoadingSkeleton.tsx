import { Card, CardContent, Skeleton } from '@soopa/ui';
import React from 'react';

export function IpOverviewLoadingSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading IP overview">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }, (_, idx) => (
          <Card key={idx}>
            <CardContent className="space-y-3 p-5">
              <Skeleton className="h-3.5 w-24" />
              <Skeleton className="h-7 w-20" />
              <Skeleton className="h-3 w-36" />
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardContent className="space-y-3 p-5">
          <div className="flex items-center justify-between">
            <Skeleton className="h-4 w-32" />
            <Skeleton className="h-7 w-40" />
          </div>
          <Skeleton className="h-44 w-full" />
        </CardContent>
      </Card>

      <Card>
        <CardContent className="space-y-3 p-5">
          <Skeleton className="h-4 w-44" />
          <Skeleton className="h-36 w-full" />
        </CardContent>
      </Card>
    </div>
  );
}
