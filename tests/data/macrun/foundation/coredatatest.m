// Core Data: a model made here, objects with the properties of their entities, relationships and their other sides, fetching, saving to
// a SQLite store and reading it in another run, child contexts, rules for deletion, validation, batches and a results controller.
#include "FoundationMini.h"
#include <stdio.h>

@interface NSArray (More)
+ (instancetype)arrayWithObjects:(const id *)o count:(NSUInteger)n;
@property (readonly) id firstObject;
- (NSArray *)sortedArrayUsingDescriptors:(NSArray *)d;
- (id)valueForKey:(NSString *)k;
- (NSString *)componentsJoinedByString:(NSString *)s;
- (id)objectAtIndexedSubscript:(NSUInteger)i;
- (NSUInteger)countByEnumeratingWithState:(void *)s objects:(id __unsafe_unretained *)b count:(NSUInteger)n;
@end
@interface NSSet (More)
- (NSArray *)sortedArrayUsingDescriptors:(NSArray *)d;
@end
@interface NSNumber (More)
+ (instancetype)numberWithDouble:(double)d;
+ (instancetype)numberWithInt:(int)i;
+ (instancetype)numberWithBool:(BOOL)b;
@end
@interface NSError : NSObject
@property (readonly) NSInteger code;
@property (readonly) NSDictionary *userInfo;
@end
@interface NSString (Parts)
- (NSArray *)componentsSeparatedByString:(NSString *)s;
@end
@interface NSDictionary (More)
@property (readonly) NSArray *allKeys;
@end
@interface NSNotificationCenter : NSObject
+ (instancetype)defaultCenter;
- (void)addObserver:(id)o selector:(SEL)s name:(NSString *)n object:(id)x;
@end
@interface NSDate (More)
+ (instancetype)dateWithTimeIntervalSinceReferenceDate:(double)t;
@property (readonly) double timeIntervalSinceReferenceDate;
@end
@interface NSObject (Asked)
- (NSDictionary *)userInfo;
- (NSUInteger)indexAtPosition:(NSUInteger)i;
- (NSString *)description;
- (id)valueForKeyPath:(NSString *)k;
- (id)valueForKey:(NSString *)k;
@end

typedef NSUInteger NSFetchRequestResultType;
@class NSManagedObjectContext, NSEntityDescription, NSManagedObjectID, NSPersistentStoreCoordinator;
@interface NSPropertyDescription : NSObject
@property (copy) NSString *name;
@property BOOL optional;
@end
@interface NSAttributeDescription : NSPropertyDescription
@property NSUInteger attributeType;
@property (strong) id defaultValue;
@end
@interface NSRelationshipDescription : NSPropertyDescription
@property (assign) NSEntityDescription *destinationEntity;
@property (assign) NSRelationshipDescription *inverseRelationship;
@property NSUInteger maxCount, minCount, deleteRule;
@property BOOL ordered;
@end
@interface NSEntityDescription : NSObject
@property (copy) NSString *name, *managedObjectClassName;
@property (strong) NSArray *properties, *uniquenessConstraints;
+ (id)insertNewObjectForEntityForName:(NSString *)n inManagedObjectContext:(NSManagedObjectContext *)c;
@end
@interface NSManagedObjectModel : NSObject
@property (strong) NSArray *entities;
@end
@interface NSPersistentStoreCoordinator : NSObject
- (instancetype)initWithManagedObjectModel:(NSManagedObjectModel *)m;
- (id)addPersistentStoreWithType:(NSString *)t configuration:(NSString *)c URL:(NSURL *)u options:(NSDictionary *)o error:(NSError **)e;
- (NSManagedObjectID *)managedObjectIDForURIRepresentation:(NSURL *)u;
@end
@interface NSFetchRequest : NSObject
+ (instancetype)fetchRequestWithEntityName:(NSString *)n;
@property (strong) id predicate;
@property (copy) NSArray *sortDescriptors, *propertiesToFetch;
@property NSUInteger fetchLimit, fetchOffset, resultType;
@end
@interface NSManagedObjectID : NSObject
@property (readonly) BOOL isTemporaryID;
- (NSURL *)URIRepresentation;
@end
@interface NSManagedObject : NSObject
@property (readonly) NSManagedObjectID *objectID;
@property (readonly) NSManagedObjectContext *managedObjectContext;
@property (readonly) BOOL hasChanges, isDeleted, isInserted;
+ (NSFetchRequest *)fetchRequest;
- (instancetype)initWithContext:(NSManagedObjectContext *)c;
- (id)valueForKey:(NSString *)k;
- (void)setValue:(id)v forKey:(NSString *)k;
- (NSDictionary *)changedValues;
- (id)mutableSetValueForKey:(NSString *)k;
- (void)awakeFromInsert;
@end
@interface NSManagedObjectContext : NSObject
- (instancetype)initWithConcurrencyType:(NSUInteger)t;
@property (strong) NSPersistentStoreCoordinator *persistentStoreCoordinator;
@property (strong) NSManagedObjectContext *parentContext;
@property (readonly) BOOL hasChanges;
@property BOOL automaticallyMergesChangesFromParent;
- (BOOL)save:(NSError **)e;
- (NSArray *)executeFetchRequest:(NSFetchRequest *)r error:(NSError **)e;
- (NSUInteger)countForFetchRequest:(NSFetchRequest *)r error:(NSError **)e;
- (id)executeRequest:(id)r error:(NSError **)e;
- (void)deleteObject:(id)o;
- (id)objectWithID:(NSManagedObjectID *)i;
- (void)rollback;
- (void)processPendingChanges;
- (void)performBlockAndWait:(void (^)(void))b;
@end
@interface NSBatchDeleteRequest : NSObject
- (instancetype)initWithFetchRequest:(NSFetchRequest *)r;
@property NSUInteger resultType;
@end
@interface NSObject (Result) - (id)result; @end
@interface NSFetchedResultsController : NSObject
- (instancetype)initWithFetchRequest:(NSFetchRequest *)r managedObjectContext:(NSManagedObjectContext *)c sectionNameKeyPath:(NSString *)k cacheName:(NSString *)n;
@property (assign) id delegate;
@property (readonly) NSArray *fetchedObjects, *sections;
- (BOOL)performFetch:(NSError **)e;
@end
@interface NSObject (Section) - (NSString *)name; - (NSUInteger)numberOfObjects; @end
extern NSString *const NSSQLiteStoreType, *const NSInMemoryStoreType, *const NSManagedObjectContextDidSaveNotification;
@interface NSPredicate2 : NSObject @end
@interface NSObject (Predicates) + (id)predicateWithFormat:(NSString *)f, ...; @end
@interface NSObject (Sorting2) + (id)sortDescriptorWithKey:(NSString *)k ascending:(BOOL)a; @end
extern Class objc_getClass(const char *);

@class Author;
@interface Book : NSManagedObject
@property (copy) NSString *title;
@property double price;
@property int pages;
@property BOOL read;
@property (strong) Author *author;
@end
@implementation Book
@dynamic title, price, pages, read, author;
- (void)awakeFromInsert { [super awakeFromInsert]; self.pages = 100; }
@end
@interface Author : NSManagedObject
@property (copy) NSString *name;
@property (strong) NSSet *books;
@end
@interface Author (Books)
- (void)addBooksObject:(Book *)b;
- (void)removeBooksObject:(Book *)b;
@end
@implementation Author
@dynamic name, books;
@end

static NSAttributeDescription *attribute(NSString *name, int type, id value, BOOL needed) {
    NSAttributeDescription *a = [NSAttributeDescription new];
    a.name = name;
    a.attributeType = type;
    a.defaultValue = value;
    a.optional = !needed;
    return a;
}

static NSRelationshipDescription *relation(NSString *name, NSEntityDescription *to, int most, int rule) {
    NSRelationshipDescription *r = [NSRelationshipDescription new];
    r.name = name;
    r.destinationEntity = to;
    r.maxCount = most;
    r.deleteRule = rule;
    r.optional = YES;
    return r;
}

static NSManagedObjectModel *model(void) {
    NSEntityDescription *author = [NSEntityDescription new], *book = [NSEntityDescription new], *tag = [NSEntityDescription new];
    author.name = author.managedObjectClassName = @"Author";
    book.name = book.managedObjectClassName = @"Book";
    tag.name = @"Tag";
    NSRelationshipDescription *books = relation(@"books", book, 0, 2), *of = relation(@"author", author, 1, 1);
    NSRelationshipDescription *tags = relation(@"tags", tag, 0, 1), *tagged = relation(@"books", book, 0, 1);
    books.inverseRelationship = of;
    of.inverseRelationship = books;
    tags.inverseRelationship = tagged;
    tagged.inverseRelationship = tags;
    author.properties = @[attribute(@"name", 700, nil, YES), books];
    book.properties = @[attribute(@"title", 700, nil, NO), attribute(@"price", 500, @1.5, NO), attribute(@"pages", 200, @0, NO),
                        attribute(@"read", 800, @NO, NO), attribute(@"added", 900, nil, NO), of, tags];
    tag.properties = @[attribute(@"word", 700, nil, NO), tagged];
    NSManagedObjectModel *m = [NSManagedObjectModel new];
    m.entities = @[author, book, tag];
    return m;
}

static NSArray *find(NSManagedObjectContext *c, NSString *entity, id predicate, NSString *key) {
    NSFetchRequest *r = [NSFetchRequest fetchRequestWithEntityName:entity];
    r.predicate = predicate;
    if (key) r.sortDescriptors = @[[objc_getClass("NSSortDescriptor") sortDescriptorWithKey:key ascending:YES]];
    return [c executeFetchRequest:r error:0];
}

static NSString *titles(NSArray *books) { return [[books valueForKey:@"title"] componentsJoinedByString:@", "]; }
#define WHERE(...) [objc_getClass("NSPredicate") predicateWithFormat:__VA_ARGS__]
#define SAY(...) puts([[NSString stringWithFormat:__VA_ARGS__] UTF8String])

@interface Watcher : NSObject @end
@implementation Watcher
- (void)saved:(id)note { SAY(@"saved: %lu new, %lu changed, %lu gone", (unsigned long)[[[note userInfo] objectForKey:@"inserted"] count],
    (unsigned long)[[[note userInfo] objectForKey:@"updated"] count], (unsigned long)[[[note userInfo] objectForKey:@"deleted"] count]); }
- (void)controllerWillChangeContent:(id)c { SAY(@"rows will change"); }
- (void)controller:(id)c didChangeObject:(id)o atIndexPath:(id)a forChangeType:(NSUInteger)t newIndexPath:(id)b {
    SAY(@"row %@: %s, from %d to %d", [o valueForKey:@"title"], t == 1 ? "new" : t == 2 ? "gone" : t == 3 ? "moved" : "changed",
        a ? (int)[a indexAtPosition:1] : -1, b ? (int)[b indexAtPosition:1] : -1);
}
- (void)controllerDidChangeContent:(id)c { SAY(@"%lu rows", (unsigned long)[[c fetchedObjects] count]); }
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        NSPersistentStoreCoordinator *psc = [[NSPersistentStoreCoordinator alloc] initWithManagedObjectModel:model()];
        NSError *e = nil;
        id store = [psc addPersistentStoreWithType:argc > 1 ? NSSQLiteStoreType : NSInMemoryStoreType configuration:nil
                                               URL:argc > 1 ? [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]] : nil options:nil error:&e];
        NSManagedObjectContext *c = [[NSManagedObjectContext alloc] initWithConcurrencyType:2];
        c.persistentStoreCoordinator = psc;
        SAY(@"store %d, %lu books in it", store != nil, (unsigned long)find(c, @"Book", nil, nil).count);
        if (find(c, @"Author", nil, nil).count) {                      /* the second run */
            for (Author *a in find(c, @"Author", nil, @"name")) {
                NSArray *mine = [a.books sortedArrayUsingDescriptors:@[[objc_getClass("NSSortDescriptor") sortDescriptorWithKey:@"title" ascending:YES]]];
                SAY(@"%@: %@", a.name, titles(mine));
            }
            Book *b = find(c, @"Book", WHERE(@"title == 'Emma'"), nil).firstObject;
            SAY(@"%@ %.2f %d %d by %@, tags %lu, %@", b.title, b.price, b.pages, b.read, b.author.name,
                (unsigned long)[[b valueForKey:@"tags"] count], [[b.objectID URIRepresentation] lastPathComponent]);
            NSDate *when = [b valueForKey:@"added"];
            SAY(@"added %.1f", when.timeIntervalSinceReferenceDate);
            return 0;
        }
        Watcher *w = [Watcher new];
        [[NSNotificationCenter defaultCenter] addObserver:w selector:@selector(saved:) name:NSManagedObjectContextDidSaveNotification object:c];
        Author *austen = [NSEntityDescription insertNewObjectForEntityForName:@"Author" inManagedObjectContext:c];
        Author *woolf = [[Author alloc] initWithContext:c];
        BOOL ok = [c save:&e];
        SAY(@"without a name: %d, %ld, %@", ok, (long)e.code, [e.userInfo objectForKey:@"NSValidationErrorKey"]);
        austen.name = @"Austen";
        woolf.name = @"Woolf";
        NSArray *names = @[@"Persuasion", @"Emma", @"Orlando", @"The Waves", @"Mansfield Park"];
        id tag = [NSEntityDescription insertNewObjectForEntityForName:@"Tag" inManagedObjectContext:c];
        [tag setValue:@"novel" forKey:@"word"];
        for (NSUInteger i = 0; i < names.count; i++) {
            Book *b = [NSEntityDescription insertNewObjectForEntityForName:@"Book" inManagedObjectContext:c];
            b.title = names[i];
            b.price = 5 + i * 2.25;
            b.pages += (int)i;
            b.read = i == 1;
            [b setValue:[NSDate dateWithTimeIntervalSinceReferenceDate:1000 * i] forKey:@"added"];
            if (i == 2 || i == 3) [woolf addBooksObject:b];
            else b.author = austen;
            [[b mutableSetValueForKey:@"tags"] addObject:tag];
        }
        SAY(@"other sides: %lu %lu, tagged %lu, orlando by %@", (unsigned long)austen.books.count, (unsigned long)woolf.books.count,
            (unsigned long)[[tag valueForKey:@"books"] count], [find(c, @"Book", WHERE(@"title BEGINSWITH 'Or'"), nil).firstObject author].name);
        SAY(@"temporary %d, changes %d", austen.objectID.isTemporaryID, c.hasChanges);
        ok = [c save:&e];
        SAY(@"save %d, temporary %d, changes %d", ok, austen.objectID.isTemporaryID, c.hasChanges);
        SAY(@"cheap: %@", titles(find(c, @"Book", WHERE(@"price < %@ AND author.name == %@", @10, @"Austen"), @"price")));
        SAY(@"any: %@", [[find(c, @"Author", WHERE(@"ANY books.title CONTAINS[c] 'wave'"), nil) valueForKey:@"name"] componentsJoinedByString:@","]);
        SAY(@"sum %@", [[find(c, @"Author", nil, @"name") firstObject] valueForKeyPath:@"books.@sum.price"]);
        NSFetchRequest *r = [NSFetchRequest fetchRequestWithEntityName:@"Book"];
        r.sortDescriptors = @[[objc_getClass("NSSortDescriptor") sortDescriptorWithKey:@"title" ascending:NO]];
        r.fetchOffset = 1;
        r.fetchLimit = 2;
        SAY(@"a page: %@, of %lu", titles([c executeFetchRequest:r error:0]), (unsigned long)[c countForFetchRequest:[NSFetchRequest fetchRequestWithEntityName:@"Book"] error:0]);
        r = [Book fetchRequest];
        r.resultType = 2;
        r.propertiesToFetch = @[@"title", @"pages"];
        r.predicate = WHERE(@"read == YES");
        SAY(@"as a dictionary: %@", [[[c executeFetchRequest:r error:0] firstObject] valueForKey:@"pages"]);

        r = [NSFetchRequest fetchRequestWithEntityName:@"Book"];
        r.sortDescriptors = @[[objc_getClass("NSSortDescriptor") sortDescriptorWithKey:@"title" ascending:YES]];
        NSFetchedResultsController *rows = [[NSFetchedResultsController alloc] initWithFetchRequest:r managedObjectContext:c sectionNameKeyPath:nil cacheName:nil];
        rows.delegate = w;
        [rows performFetch:0];
        SAY(@"rows: %@", titles(rows.fetchedObjects));

        NSManagedObjectContext *child = [[NSManagedObjectContext alloc] initWithConcurrencyType:2];
        child.parentContext = c;
        Book *mine = find(child, @"Book", WHERE(@"title == 'Emma'"), nil).firstObject, *his = find(c, @"Book", WHERE(@"title == 'Emma'"), nil).firstObject;
        mine.price = 99;
        SAY(@"in the child %.0f, in the parent %.1f, changed %@", mine.price, his.price, [mine.changedValues.allKeys componentsJoinedByString:@","]);
        [child save:0];
        SAY(@"after its save %.0f, the parent has changes %d", his.price, c.hasChanges);
        [c processPendingChanges];
        his.title = @"Zemma";
        [c processPendingChanges];
        [c rollback];
        SAY(@"rolled back: %@ %.1f", his.title, his.price);
        his.read = YES;
        his.author = woolf;
        SAY(@"moved: %lu %lu", (unsigned long)austen.books.count, (unsigned long)woolf.books.count);
        his.author = austen;

        [c deleteObject:woolf];
        SAY(@"the rule: %lu books left", (unsigned long)find(c, @"Book", nil, nil).count);
        [c save:0];
        Book *again = [c objectWithID:[psc managedObjectIDForURIRepresentation:[his.objectID URIRepresentation]]];
        SAY(@"by its address: %d", again == his);
        NSBatchDeleteRequest *batch = [[NSBatchDeleteRequest alloc] initWithFetchRequest:[NSFetchRequest fetchRequestWithEntityName:@"Tag"]];
        batch.resultType = 2;
        SAY(@"in a batch: %@", [[c executeRequest:batch error:0] result]);
        SAY(@"%@", [[[austen description] componentsSeparatedByString:@"("] objectAtIndex:1]);
    }
    return 0;
}
